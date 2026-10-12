"""本地升级入口；完整清单预检后，通过公开服务原子回填。"""

from hashlib import sha256

from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone
from pydantic import BaseModel, ConfigDict, StrictInt, ValidationError

from modules.audit import services as audit
from modules.iam.models import User

from ..models import Organization, Position


class MappingRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company_id: StrictInt


class DepartmentRow(MappingRow):
    department_id: StrictInt


class PositionRow(MappingRow):
    position_id: StrictInt


class PersonRow(MappingRow):
    person_id: StrictInt


class AssignmentRow(MappingRow):
    assignment_id: StrictInt


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inventory_digest: str
    departments: list[DepartmentRow]
    positions: list[PositionRow]
    people: list[PersonRow]
    assignments: list[AssignmentRow]


def _parse_manifest(manifest, inventory_bytes):
    try:
        data = Manifest.model_validate(manifest, strict=True)
    except ValidationError:
        raise ValueError("映射格式无效：必须明确正整数 ID，不允许未知字段") from None
    if data.inventory_digest != sha256(inventory_bytes).hexdigest():
        raise ValueError("盘点哈希不匹配")
    mappings = {}
    for group, key in [
        ("departments", "department_id"),
        ("positions", "position_id"),
        ("people", "person_id"),
        ("assignments", "assignment_id"),
    ]:
        rows = getattr(data, group)
        values = {getattr(row, key): row.company_id for row in rows}
        if len(rows) != len(values) or any(k <= 0 or v <= 0 for k, v in values.items()):
            raise ValueError("映射存在重复或无效 ID")
        mappings[group] = values
    return data, mappings


def _validate_inventory(report, current):
    if report.get("report_version") != 1 or not report.get("model_collection_available"):
        raise ValueError("盘点未完成模型采集，禁止回填")
    if report.get("database", {}).get("name") != connection.settings_dict["NAME"]:
        raise ValueError("盘点数据库与当前数据库不一致")
    migrations = report.get("migrations", {})
    if any(
        migrations.get(key, True) for key in ["pending", "unknown_applied", "inconsistent_history"]
    ):
        raise ValueError("盘点迁移历史未对齐，禁止回填")
    for group, rows in current.items():
        if report.get(group) != rows:
            raise ValueError("盘点已过期，请重新盘点及确认")
    for key in [
        "department_cycles",
        "unknown_organization_types",
        "assignment_projection_conflicts",
        "multiple_current_primary_assignments",
        "invalid_assignment_periods",
        "future_open_primary_assignments",
    ]:
        if report.get(key) != []:
            raise ValueError("盘点存在未处理的结构或任职冲突")


@transaction.atomic
def apply_company_mapping(actor_id, *, manifest, inventory, inventory_bytes, apply=False):
    from modules.hr import services as hr

    from ..services import lock_structure_mutation

    data, mappings = _parse_manifest(manifest, inventory_bytes)
    # 等锁超时只返回失败，不能无限阻塞运行中的业务。
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '5s'")
    lock_structure_mutation()
    actor = (
        User.objects.select_for_update()
        .filter(pk=actor_id, is_active=True, is_superuser=True)
        .first()
    )
    if actor is None:
        raise ValueError("确认人必须是有效的超级管理员")
    with connection.cursor() as cursor:
        for model in [Organization, Position]:
            cursor.execute(
                f"LOCK TABLE {connection.ops.quote_name(model._meta.db_table)} "
                "IN SHARE ROW EXCLUSIVE MODE"
            )
    hr.lock_company_backfill()
    organizations = list(
        Organization.objects.order_by("pk").values(
            "organization_id",
            "organization_code",
            "organization_name",
            "parent_id",
            "organization_type",
            "status",
        )
    )
    positions = list(
        Position.objects.order_by("pk").values(
            "position_id",
            "position_code",
            "position_name",
            "organization_id",
            "status",
        )
    )
    current = {
        "organizations": organizations,
        "positions": positions,
        **hr.company_backfill_inventory(),
    }
    _validate_inventory(inventory, current)
    companies = [row for row in organizations if row["organization_type"] == "COMPANY"]
    if (
        len(companies) != 1
        or companies[0]["parent_id"] is not None
        or companies[0]["status"] != "ACTIVE"
    ):
        raise ValueError("必须先明确建立唯一的启用公司根节点")
    company_id = companies[0]["organization_id"]
    if Organization.objects.get(pk=company_id).company_id is not None:
        raise ValueError("公司根节点不能归属其他公司")
    expected = {
        "departments": {
            r["organization_id"] for r in organizations if r["organization_type"] == "DEPARTMENT"
        },
        "positions": {r["position_id"] for r in positions},
        "people": {r["person_id"] for r in current["people"]},
        "assignments": {r["assignment_id"] for r in current["assignments"]},
    }
    for group, values in mappings.items():
        if set(values) != expected[group]:
            raise ValueError(f"{group} 映射必须完整且仅包含实际 ID")
        if any(value != company_id for value in values.values()):
            raise ValueError("映射必须指向唯一公司，不能指向部门或第二家公司")
    for row in current["people"] + current["assignments"]:
        if (
            row["organization_id"] is not None
            and row["organization_id"] not in expected["departments"]
        ):
            raise ValueError("人员或任职引用了非部门节点")
    # 新公司级职位可以没有旧部门关系，但其公司必须已经明确；不能借回填猜归属。
    explicit_company_positions = set(
        Position.objects.filter(company_id=company_id).values_list("pk", flat=True)
    )
    for row in positions:
        if row["organization_id"] is None:
            if row["position_id"] not in explicit_company_positions:
                raise ValueError("无部门关系的职位必须已明确公司归属")
        elif row["organization_id"] not in expected["departments"]:
            raise ValueError("旧职位引用了非部门节点")
    for model in [Organization, Position]:
        if model.objects.exclude(company=None).exclude(company_id=company_id).exists():
            raise ValueError("已有公司归属冲突，禁止覆盖")
    changes = {
        "departments": Organization.objects.filter(
            organization_type="DEPARTMENT", company=None
        ).count(),
        "positions": Position.objects.filter(company=None).count(),
    }
    # HR 首次预检不写；组织字段落库后再复核部门/职位关联并写 HR。
    changes.update(
        hr.backfill_company_ownership(
            actor,
            company_id=company_id,
            person_ids=mappings["people"],
            assignment_ids=mappings["assignments"],
        )
    )
    if apply and any(changes.values()):
        for model, filters in [(Organization, {"organization_type": "DEPARTMENT"}), (Position, {})]:
            model.objects.filter(company=None, **filters).update(
                company_id=company_id, version=F("version") + 1, updated_at=timezone.now()
            )
        hr.backfill_company_ownership(
            actor,
            company_id=company_id,
            person_ids=mappings["people"],
            assignment_ids=mappings["assignments"],
            apply=True,
        )
        audit.record_business_operation(
            actor=actor,
            action="company_mapping.applied",
            object_type="company_mapping",
            object_id=company_id,
            after={
                "inventory_digest": data.inventory_digest,
                "manifest_digest": sha256(manifest_bytes(manifest)).hexdigest(),
                "changes": changes,
            },
        )
    return {"mode": "APPLIED" if apply else "DRY_RUN", "company_id": company_id, "changes": changes}


def manifest_bytes(manifest):
    import json

    return json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
