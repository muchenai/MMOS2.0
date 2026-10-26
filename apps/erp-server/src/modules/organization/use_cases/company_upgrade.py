"""只供本地升级命令调用；不改变 HTTP 公司权限或全局权限模式。"""

from hashlib import sha256
from uuid import uuid4

from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone
from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError

from modules.audit import services as audit
from modules.iam.models import User

from ..models import Organization, Position
from .company_mapping import _validate_inventory, manifest_bytes
from .model_inventory import _assignment_inventory, _migration_inventory, _structure_inventory


class InitializationManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    inventory_digest: str
    company_name: str = Field(min_length=1, max_length=128)
    root_department_ids: list[StrictInt]


@transaction.atomic
def initialize_company_upgrade(actor_id, *, manifest, inventory, inventory_bytes, apply=False):
    from modules.hr import services as hr
    from modules.iam.services import advance_authorization_revision

    from ..services import lock_structure_mutation

    try:
        data = InitializationManifest.model_validate(manifest)
    except ValidationError:
        raise ValueError("初始化清单格式无效") from None
    if data.inventory_digest != sha256(inventory_bytes).hexdigest():
        raise ValueError("盘点哈希不匹配")
    ids = data.root_department_ids
    if len(ids) != len(set(ids)) or any(pk <= 0 for pk in ids):
        raise ValueError("顶层部门 ID 重复或无效")
    if any(ord(c) < 32 for c in data.company_name):
        raise ValueError("公司名称包含控制字符")
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '5s'")
    lock_structure_mutation()
    actor = (
        User.objects.select_for_update(of=("self",))
        .filter(
            pk=actor_id,
            is_active=True,
            is_superuser=True,
            is_integration_principal=False,
            integration_authorities__isnull=True,
        )
        .first()
    )
    if actor is None:
        raise ValueError("确认人必须是有效的交互超级管理员")
    with connection.cursor() as cursor:
        for model in [Organization, Position]:
            cursor.execute(
                f"LOCK TABLE {connection.ops.quote_name(model._meta.db_table)} "
                "IN SHARE ROW EXCLUSIVE MODE"
            )
    hr.lock_company_backfill()
    migrations = _migration_inventory()
    if migrations["requires_review"] or not migrations["safe_for_model_queries"]:
        raise ValueError("当前迁移图未完整对齐，禁止初始化")
    for key in ("applied", "code_leaf_nodes"):
        if {tuple(row) for row in inventory.get("migrations", {}).get(key, [])} != {
            tuple(row) for row in migrations[key]
        }:
            raise ValueError("盘点后迁移图已变化，请重新盘点")
    structure, assignments = _structure_inventory(), _assignment_inventory()
    current = {
        "organizations": structure["organizations"],
        "positions": structure["positions"],
        "people": assignments["people"],
        "assignments": assignments["assignments"],
    }
    _validate_inventory(inventory, current)
    # 盘点签名不是信任边界，再次用锁内实况验证结构与任职问题。
    _validate_inventory({**inventory, **structure, **assignments}, current)
    if structure["companies"]:
        raise ValueError("公司已存在，禁止重复初始化；请使用归属回填工具")
    if (
        Organization.objects.exclude(company=None).exists()
        or Position.objects.exclude(company=None).exists()
    ):
        raise ValueError("已有公司归属冲突")
    organizations = structure["organizations"]
    all_ids = {row["organization_id"] for row in organizations}
    if any(
        row["parent_id"] is not None and row["parent_id"] not in all_ids for row in organizations
    ):
        raise ValueError("存在未确认的上级节点")
    roots = {row["organization_id"] for row in organizations if row["parent_id"] is None}
    if set(ids) != roots:
        raise ValueError("顶层部门清单必须完整且仅包含当前顶层部门")
    result = {
        "mode": "APPLIED" if apply else "DRY_RUN",
        "company_id": None,
        "root_department_count": len(ids),
    }
    if not apply:
        return result
    company = Organization.objects.create(
        organization_code=f"ORG-{uuid4().hex[:16].upper()}",
        organization_name=data.company_name,
        organization_type="COMPANY",
        status="ACTIVE",
    )
    Organization.objects.filter(pk__in=ids).update(
        parent=company, version=F("version") + 1, updated_at=timezone.now()
    )
    advance_authorization_revision()
    audit.record_business_operation(
        actor=actor,
        action="company_upgrade.initialized",
        object_type="company_upgrade",
        object_id=company.pk,
        after={
            "inventory_digest": data.inventory_digest,
            "manifest_digest": sha256(manifest_bytes(manifest)).hexdigest(),
            "root_department_ids": sorted(ids),
        },
    )
    result["company_id"] = company.pk
    return result
