"""Project-owned facts; integration owns all source and attachment I/O."""

import json
import re
from datetime import date, datetime
from urllib.parse import urlencode

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_date, parse_datetime
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.services import project_has_permission, project_permission_scope
from modules.integration.models import ProjectIncentiveSource
from modules.organization.models import Organization
from modules.organization.services import lock_structure_mutation

from ..models import (
    Project,
    ProjectIncentiveAssociation,
    ProjectIncentivePlan,
    ProjectIncentiveRevision,
)
from ..project_names import project_name_key
from .access import project_for_actor, visible_projects

VIEW = "annotation.view_project_incentive_plans"
SENSITIVE = "annotation.view_project_incentive_sensitive_attachments"
LINK = "annotation.link_project_incentive_plans"
SOURCE_STATES = {"APPROVED", "PENDING", "REJECTED", "CANCELED", "REVERTED", "DELETED"}
IDENTITY_FIELDS = ("company_id", "app_id", "tenant_key", "approval_code")


def _company_scope_resolved(source):
    return list(
        Organization.objects.filter(organization_type="COMPANY", status="ACTIVE")
        .order_by("pk")
        .values_list("pk", flat=True)[:2]
    ) == [source.company_id]


def _source_current(plan):
    source = plan.source
    return (
        source.company.status == "ACTIVE"
        and source.tenant_key in settings.FEISHU_ALLOWED_TENANT_KEYS
        and all(getattr(plan, field) == getattr(source, field) for field in IDENTITY_FIELDS)
    )


def _revision(plan):
    snapshot = {
        key: getattr(plan, key)
        for key in (
            "project_id",
            "serial_number",
            "execution_date",
            "approved_at",
            "applicant_name",
            "is_current",
            "association_status",
            *IDENTITY_FIELDS,
        )
    }
    ProjectIncentiveRevision.objects.create(
        plan=plan,
        version=plan.version,
        generation=plan.generation,
        source_status=plan.source_status,
        source_project_name=plan.source_project_name,
        digest=plan.digest,
        snapshot=json.loads(json.dumps(snapshot, cls=DjangoJSONEncoder)),
    )


def _source_values(values):
    status = values.get("status")
    digest = values.get("digest")
    if status not in SOURCE_STATES or not isinstance(digest, str) or not 1 <= len(digest) <= 64:
        raise HttpError(422, "来源状态或摘要无效，保留已有方案")
    result = {"source_status": status, "digest": digest, "is_current": status == "APPROVED"}
    if status != "APPROVED":
        return result
    for field, maximum in (("project_name", 200), ("serial_number", 128), ("applicant_name", 200)):
        value = values.get(field, "")
        if (
            not isinstance(value, str)
            or len(value) > maximum
            or field == "project_name"
            and not value.strip()
        ):
            raise HttpError(422, "来源方案字段无效")
        result["source_project_name" if field == "project_name" else field] = value
    execution = values.get("execution_date")
    approved = values.get("approved_at")
    try:
        execution = parse_date(execution) if isinstance(execution, str) else execution
        approved = parse_datetime(approved) if isinstance(approved, str) else approved
    except (ValueError, TypeError):
        raise HttpError(422, "来源日期无效") from None
    if not isinstance(execution, date) or isinstance(execution, datetime):
        raise HttpError(422, "来源执行日期无效")
    if approved is not None and (not isinstance(approved, datetime) or approved.tzinfo is None):
        raise HttpError(422, "来源审批时间无效")
    result.update(execution_date=execution, approved_at=approved)
    return result


@transaction.atomic
def apply_project_incentive_source(source_id, generation, instance_code, values):
    """Internal writer; the source row and current generation are checked under lock."""
    lock_structure_mutation()
    source = get_object_or_404(
        ProjectIncentiveSource.objects.select_for_update().select_related("company"), pk=source_id
    )
    if not source.enabled or source.generation != generation or source.company.status != "ACTIVE":
        raise HttpError(409, "来源配置已变化或停用")
    if not isinstance(instance_code, str) or not 1 <= len(instance_code) <= 128:
        raise HttpError(422, "审批实例标识无效")
    normalized = _source_values(values)
    identity = {key: getattr(source, key) for key in IDENTITY_FIELDS}
    plan = (
        ProjectIncentivePlan.objects.select_for_update()
        .filter(**identity, instance_code=instance_code)
        .first()
    )
    if (
        plan
        and plan.digest == normalized["digest"]
        and plan.source_status == normalized["source_status"]
        and plan.generation == generation
    ):
        return plan
    if not plan:
        if normalized["source_status"] != "APPROVED":
            return None
        project = None
        status = "COMPANY_SCOPE_UNRESOLVED"
        if _company_scope_resolved(source):
            matches = list(
                Project.objects.filter(is_legacy=False)
                .annotate(incentive_name_key=project_name_key("project_name"))
                .filter(
                    incentive_name_key=project_name_key(
                        models.Value(normalized["source_project_name"])
                    )
                )[:2]
            )
            project = matches[0] if len(matches) == 1 else None
            status = "LINKED" if project else "UNMATCHED"
        plan = ProjectIncentivePlan.objects.create(
            source=source,
            generation=generation,
            instance_code=instance_code,
            **identity,
            project=project,
            association_status=status,
            **normalized,
        )
    else:
        for key, value in normalized.items():
            setattr(plan, key, value)
        plan.generation = generation
        plan.source = source
        plan.version += 1
        plan.save()
    _revision(plan)
    return plan


def _require_view(actor, plan):
    if plan.project_id:
        project = project_for_actor(actor, plan.project_id)
        if not project_has_permission(actor, VIEW, owner_person_id=project.pm_id):
            raise PermissionDenied
    elif (
        project_permission_scope(actor, LINK) != "all"
        or project_permission_scope(actor, VIEW) != "all"
        or not _unmatched_rows(actor).filter(pk=plan.pk).exists()
    ):
        raise PermissionDenied


def _rows():
    return ProjectIncentivePlan.objects.select_related("source__company", "project")


def _unmatched_rows(actor):
    from modules.integration.services import project_incentive_accessible_source_ids

    # Without a project there is no project ownership boundary to rely on.
    return _rows().filter(
        project__isnull=True,
        source_id__in=project_incentive_accessible_source_ids(actor),
        tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
        **{field: models.F("source__" + field) for field in IDENTITY_FIELDS},
    )


def _result(plan, *, summary=None):
    from modules.integration.services import project_incentive_sync_summary

    result = {
        key: getattr(plan, key)
        for key in (
            "id",
            "project_id",
            "source_project_name",
            "serial_number",
            "execution_date",
            "approved_at",
            "applicant_name",
            "source_status",
            "association_status",
            "version",
            "created_at",
            "updated_at",
        )
    }
    result["is_current"] = plan.is_current and _source_current(plan)
    result.update(
        summary
        if summary is not None
        else project_incentive_sync_summary(
            plan.source_id, plan.instance_code, generation=plan.generation
        )
    )
    if not _source_current(plan):
        result.update(sync_status="FAILED", sync_reason="来源身份或公司状态已变化，请重新核验")
    return result


def _page(rows, offset, limit):
    from modules.integration.services import project_incentive_sync_summaries

    plans = list(rows[offset : offset + limit])
    summaries = project_incentive_sync_summaries(
        [(plan.source_id, plan.generation, plan.instance_code) for plan in plans]
    )
    return {
        "items": [
            _result(plan, summary=summaries[(plan.source_id, plan.generation, plan.instance_code)])
            for plan in plans
        ],
        "total": rows.count(),
    }


def project_incentive_plans(actor, project_id, offset=0, limit=20):
    project = project_for_actor(actor, project_id)
    if not project_has_permission(actor, VIEW, owner_person_id=project.pm_id):
        raise PermissionDenied
    rows = _rows().filter(project=project).order_by("-approved_at", "-id")
    return _page(rows, offset, limit)


def unmatched_project_incentive_plans(actor, offset=0, limit=20):
    if (
        project_permission_scope(actor, LINK) != "all"
        or project_permission_scope(actor, VIEW) != "all"
    ):
        raise PermissionDenied
    rows = _unmatched_rows(actor).order_by("-id")
    return _page(rows, offset, limit)


def project_incentive_plan_detail(actor, plan_id):
    from modules.integration.services import project_incentive_attachment_metadata

    plan = get_object_or_404(_rows(), pk=plan_id)
    _require_view(actor, plan)
    result = _result(plan)
    result.update(
        attachments=project_incentive_attachment_metadata(actor, plan.pk)
        if result["is_current"]
        else [],
        history=list(
            plan.revisions.order_by("version").values(
                "version", "source_status", "source_project_name", "digest", "recorded_at"
            )
        ),
        can_link=not plan.project_id
        and result["is_current"]
        and _company_scope_resolved(plan.source)
        and project_permission_scope(actor, LINK) == "all",
        source_entry_url=_source_entry(actor, plan) if result["is_current"] else None,
    )
    return result


def _source_entry(actor, plan):
    # The source approval contains the complete form, including sensitive attachments.
    try:
        authorize_project_incentive_attachment(actor, plan.pk, sensitive=True)
    except PermissionDenied:
        return None
    if not re.fullmatch(
        r"(?:[0-9]+|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})",
        plan.instance_code,
    ):
        return None
    return "https://applink.feishu.cn/client/mini_program/open?" + urlencode(
        {
            "mode": "appCenter",
            "appId": "cli_9cb844403dbb9108",
            "path": f"pc/pages/in-process/index?instanceId={plan.instance_code}",
        }
    )


def authorize_project_incentive_attachment(actor, plan_id, sensitive=False):
    plan = get_object_or_404(_rows(), pk=plan_id)
    _require_view(actor, plan)
    if sensitive:
        allowed = (
            project_has_permission(actor, SENSITIVE, owner_person_id=plan.project.pm_id)
            if plan.project_id
            else project_permission_scope(actor, SENSITIVE) == "all"
        )
        if not allowed:
            raise PermissionDenied
    if not plan.is_current or not _source_current(plan):
        raise HttpError(409, "方案来源已失效，请重新核验")
    return {
        "source_id": plan.source_id,
        "generation": plan.generation,
        "instance_code": plan.instance_code,
        "version": plan.version,
        **{key: getattr(plan, key) for key in IDENTITY_FIELDS},
    }


def project_incentive_association_options(actor, plan_id, search="", offset=0, limit=20):
    plan = get_object_or_404(_rows(), pk=plan_id)
    _require_view(actor, plan)
    if project_permission_scope(actor, LINK) != "all":
        raise PermissionDenied
    if not _source_current(plan) or not _company_scope_resolved(plan.source):
        raise HttpError(409, "项目公司归属尚未明确，不能关联")
    rows = (
        visible_projects(actor)
        .filter(project_name__icontains=search.strip())
        .order_by("project_name", "pk")
    )
    return {
        "items": [
            {"id": p.pk, "project_code": p.project_code, "project_name": p.project_name}
            for p in rows[offset : offset + limit]
        ],
        "total": rows.count(),
    }


@transaction.atomic
def associate_project_incentive_plan(actor, plan_id, values):
    from ..project_incentive_api import IncentiveAssociationInput

    data = validated(IncentiveAssociationInput, values)
    lock_structure_mutation()
    source_id = get_object_or_404(ProjectIncentivePlan, pk=plan_id).source_id
    source = ProjectIncentiveSource.objects.select_for_update().get(pk=source_id)
    plan = get_object_or_404(_rows().select_for_update(of=("self",)), pk=plan_id)
    _require_view(actor, plan)
    if project_permission_scope(actor, LINK) != "all":
        raise PermissionDenied
    project = project_for_actor(actor, data["project_id"])
    if not project_has_permission(actor, VIEW, owner_person_id=project.pm_id):
        raise PermissionDenied
    if not _source_current(plan) or not _company_scope_resolved(source) or not plan.is_current:
        raise HttpError(409, "来源已失效或项目公司归属尚未明确，不能关联")
    previous = ProjectIncentiveAssociation.objects.filter(
        plan=plan, actor=actor, request_id=data["request_id"]
    ).first()
    if previous:
        if previous.project_id != project.pk or previous.input_version != data["version"]:
            raise HttpError(409, "请求标识已用于其他关联参数")
        return previous.result
    if plan.version != data["version"] or plan.project_id:
        raise HttpError(409, "方案已更新或已关联，请刷新后重试")
    plan.project = project
    plan.association_status = "LINKED"
    plan.version += 1
    plan.save(update_fields=["project", "association_status", "version", "updated_at"])
    _revision(plan)
    record_business_operation(
        actor=actor,
        action="project_incentive.associated",
        object_type="project_incentive",
        object_id=plan.pk,
        before={"project_id": None, "version": data["version"]},
        after={"project_id": project.pk, "version": plan.version},
    )
    result = json.loads(json.dumps(_result(plan), cls=DjangoJSONEncoder))
    ProjectIncentiveAssociation.objects.create(
        plan=plan,
        actor=actor,
        request_id=data["request_id"],
        project=project,
        input_version=data["version"],
        result=result,
    )
    return result


def project_incentive_visible_plan_labels(actor, pairs):
    """Return authorized (serial_number, source_project_name) by (source_id, instance_code)."""
    clean = [(int(sid), str(code)) for sid, code in pairs if sid and code]
    if not clean:
        return {}
    source_ids = {sid for sid, _ in clean}
    instance_codes = {code for _, code in clean}
    labels = {}
    for plan in _rows().filter(source_id__in=source_ids, instance_code__in=instance_codes):
        if (plan.source_id, plan.instance_code) not in clean or not _source_current(plan):
            continue
        try:
            _require_view(actor, plan)
        except (PermissionDenied, Http404):
            continue
        labels[(plan.source_id, plan.instance_code)] = {
            "serial_number": plan.serial_number,
            "source_project_name": plan.source_project_name,
        }
    return labels
