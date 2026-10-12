"""规范化主数据/映射摘要；包含内容与版本，不用 JSON 快照判定身份或权限。"""

import hashlib
import json

from django.db.models import Q
from django.utils import timezone

from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import AuthorizationRevision, FeishuIdentity, UserPersonLink
from modules.organization.models import (
    FeishuDepartmentMapping,
    FeishuPositionMapping,
    Organization,
    Position,
)

from ..models import FeishuPersonMapping


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str
        ).encode()
    ).hexdigest()


def revision():
    return AuthorizationRevision.objects.filter(pk=1).values_list("version", flat=True).first() or 0


def master_digest(config):
    people = Person.objects.filter(company=config.company)
    departments = Organization.objects.filter(Q(company=config.company) | Q(pk=config.company_id))
    scoped = dict(app_id=config.app_id, tenant_key=config.tenant.tenant_key)
    tables = [
        people,
        departments,
        Position.objects.filter(company=config.company),
        EmploymentAssignment.objects.filter(company=config.company),
        FeishuPersonMapping.objects.filter(app_id=config.app_id, tenant=config.tenant),
        FeishuDepartmentMapping.objects.filter(**scoped),
        FeishuPositionMapping.objects.filter(**scoped),
        FeishuIdentity.objects.filter(**scoped),
        UserPersonLink.objects.filter(person__in=people),
    ]
    # 白名单只读行，绝不纳入密码、Token、手机号或其他敏感主档。
    fields = [
        (
            "pk",
            "employee_no",
            "name",
            "company_id",
            "organization_id",
            "position_id",
            "person_type",
            "status",
            "employment_status",
            "assignment_version",
            "updated_at",
        ),
        (
            "pk",
            "company_id",
            "parent_id",
            "organization_name",
            "organization_type",
            "status",
            "version",
        ),
        ("pk", "company_id", "position_name", "status", "version"),
        (
            "pk",
            "person_id",
            "company_id",
            "organization_id",
            "position_id",
            "is_primary",
            "status",
            "effective_from",
            "effective_to",
        ),
        ("pk", "person_id", "open_id", "user_id", "union_id", "employee_no_snapshot", "version"),
        ("pk", "organization_id", "external_id", "version"),
        ("pk", "position_id", "external_value", "external_value_type", "version"),
        ("pk", "user_id", "open_id", "feishu_user_id", "union_id", "employee_no", "is_active"),
        ("pk", "user_id", "person_id"),
    ]
    return digest(
        dict(
            business_date=timezone.localdate(),
            tables=[
                list(rows.order_by("pk").values(*columns))
                for rows, columns in zip(tables, fields, strict=True)
            ],
        )
    )


def preview_digest(batch, items, config):
    return digest(
        dict(
            batch_id=batch.pk,
            schema_version=batch.schema_version,
            direction=batch.direction,
            app_id=batch.app_id,
            tenant_key=batch.tenant_key,
            company_id=config.company_id,
            config_version=batch.config_version,
            authority_mode=config.authority_mode,
            authorization_version=batch.authorization_version,
            master_data_digest=batch.master_data_digest,
            scope_proof=batch.details.get("scope_proof"),
            items=[
                dict(
                    key=i.item_key,
                    external_id=i.external_id,
                    kind=i.entity_kind,
                    classification=i.classification,
                    action=i.action,
                    status=i.status,
                    error=i.error_code,
                    person_id=i.person_id,
                    organization_id=i.organization_id,
                    position_id=i.position_id,
                    expected_version=i.expected_version,
                    version=i.version,
                    payload_digest=i.payload_digest,
                    before_digest=digest(i.before_snapshot),
                    decision=i.decision,
                    decided_by_id=i.decided_by_id,
                    decided_at=i.decided_at,
                )
                for i in sorted(items, key=lambda row: row.item_key)
            ],
        )
    )
