"""离线升级工具使用的 HR 公司归属服务；不创建任职或历史名称。"""

from django.core.exceptions import PermissionDenied
from django.db import connection
from django.db.models import F
from django.utils import timezone

from modules.organization.models import Organization

from ..models import EmploymentAssignment, Person


def company_backfill_inventory():
    """只读稳定 ID 投影，字段与升级前盘点一致，不返回姓名或工号。"""
    people = list(
        Person.objects.order_by("pk").values(
            "person_id",
            "status",
            "person_type",
            "employment_status",
            "organization_id",
            "position_id",
            "manager_id",
        )
    )
    assignments = list(
        EmploymentAssignment.objects.order_by("pk").values(
            "assignment_id",
            "person_id",
            "is_primary",
            "status",
            "effective_from",
            "effective_to",
            "organization_id",
            "position_id",
            "manager_id",
        )
    )
    for row in assignments:
        for field in ["effective_from", "effective_to"]:
            row[field] = row[field].isoformat() if row[field] is not None else None
    return {"people": people, "assignments": assignments}


def lock_company_backfill():
    if not connection.in_atomic_block:
        raise ValueError("公司回填必须在统一升级事务内运行")
    with connection.cursor() as cursor:
        for model in [Person, EmploymentAssignment]:
            cursor.execute(
                f"LOCK TABLE {connection.ops.quote_name(model._meta.db_table)} "
                "IN SHARE ROW EXCLUSIVE MODE"
            )


def backfill_company_ownership(actor, *, company_id, person_ids, assignment_ids, apply=False):
    """只允许超级管理员在升级事务中写本模块，所有记录明确列出。"""
    if not actor or not actor.is_active or not actor.is_superuser:
        raise PermissionDenied
    lock_company_backfill()
    company = Organization.objects.get(pk=company_id)
    if company.organization_type != "COMPANY" or company.status != "ACTIVE":
        raise ValueError("公司节点无效")
    if set(person_ids) != set(Person.objects.values_list("pk", flat=True)) or set(
        assignment_ids
    ) != set(EmploymentAssignment.objects.values_list("pk", flat=True)):
        raise ValueError("人员及任职映射必须完整")
    for model in [Person, EmploymentAssignment]:
        if model.objects.exclude(company_id=None).exclude(company_id=company_id).exists():
            raise ValueError("已有公司归属冲突，禁止覆盖")
    assignments = EmploymentAssignment.objects.select_related("organization", "position", "person")
    for row in assignments:
        if row.effective_to is not None and row.effective_to < row.effective_from:
            raise ValueError("任职日期冲突，禁止回填")
        if row.is_primary and row.status == "ACTIVE" and row.effective_to is None:
            if row.effective_from > timezone.localdate():
                raise ValueError("未来任职不能作为当前投影")
            if any(
                getattr(row, field) != getattr(row.person, field)
                for field in [
                    "organization_id",
                    "position_id",
                    "manager_id",
                    "employment_type",
                    "job_level",
                ]
            ):
                raise ValueError("人员与当前任职投影冲突，禁止回填")
        # dry-run 的组织归属尚未写入；由调用方完整验证目标映射。
        if apply and (
            row.organization.company_id != company_id
            or (row.position_id and row.position.company_id != company_id)
        ):
            raise ValueError("任职部门/职位公司不一致")
    changes = {
        "people": Person.objects.filter(company=None).count(),
        "assignments": EmploymentAssignment.objects.filter(company=None).count(),
    }
    if apply:
        Person.objects.filter(company=None).update(
            company_id=company_id,
            assignment_version=F("assignment_version") + 1,
            updated_at=timezone.now(),
        )
        EmploymentAssignment.objects.filter(company=None).update(
            company_id=company_id,
            updated_at=timezone.now(),
        )
    return changes
