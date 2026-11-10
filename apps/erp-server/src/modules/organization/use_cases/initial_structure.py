"""2.8.0确认的部门结构：先预览再建立，不按同名自动合并旧部门。"""

import hashlib
import json
from uuid import NAMESPACE_URL, uuid5

from django.db import transaction
from ninja.errors import HttpError

from ..models import Organization
from .department_authorization import department_guard
from .resource_validation import active_company

INITIAL_DEPARTMENTS = (
    ("总经办", ()),
    ("财务法务合规部", ()),
    ("人才与专家网络中心", ("人才开发部", "人才发展部", "HRBP与组织发展部", "人事运营与薪酬部")),
    ("品牌策划与内容传播部", ()),
    ("AI平台与数据治理中心", ("开发部", "智能产品方案部", "IT部")),
    ("行政与职场运营部", ()),
    ("客户增长与战略解决方案部", ()),
    ("PMO经营治理办公室", ()),
    (
        "AI数据交付中心",
        (
            "方言交付线",
            "多语种交付线",
            "代码工程交付线",
            "视听多模态交付线",
            "通用评测交付线",
            "专家任务构建交付线",
            "物理智能交付线",
        ),
    ),
)


@transaction.atomic
def initialize_department_structure(actor, *, company_id, apply=False, fingerprint=None):
    from ..services import lock_structure_mutation, save_department_profile

    lock_structure_mutation()
    scope, _, _ = department_guard(actor)
    # 初始化覆盖全公司，局部部门权限不能借初始化把资料写到范围外。
    for operation in ("view_departments", "create_department"):
        allowed = scope(operation)
        if not allowed.allow_all or allowed.deny_all:
            from django.core.exceptions import PermissionDenied

            raise PermissionDenied
    company = active_company(company_id)
    current = list(Organization.objects.filter(organization_type="DEPARTMENT").order_by("pk"))
    snapshot = [
        (r.pk, r.version, r.organization_name, r.parent_id, r.company_id, str(r.deleted_at))
        for r in current
    ]
    token = hashlib.sha256(
        json.dumps([actor.pk, company.pk, company.version, snapshot], ensure_ascii=False).encode()
    ).hexdigest()
    plan = []
    planned_ids = {}
    for root_name, children in INITIAL_DEPARTMENTS:
        for name, parent_name, order in [(root_name, None, len(plan))] + [
            (name, root_name, i) for i, name in enumerate(children)
        ]:
            path = f"{parent_name}/{name}" if parent_name else name
            key = uuid5(NAMESPACE_URL, f"mmos-2.8.0-departments/{company.pk}/{path}")
            own = next((r for r in current if r.creation_key == key), None)
            parent_id = company.pk if parent_name is None else planned_ids.get(parent_name)
            matching = [
                r
                for r in current
                if r.company_id == company.pk
                and r.parent_id == parent_id
                and r.organization_name.strip() == name
            ]
            state = (
                "REVIEW_REQUIRED"
                if own and own.deleted_at
                else "KEEP"
                if own
                else "REVIEW_REQUIRED"
                if matching
                else "CREATE"
            )
            planned_ids[name] = own.pk if own else matching[0].pk if len(matching) == 1 else None
            plan.append(
                dict(
                    name=name,
                    parent_name=parent_name,
                    action=state,
                    key=key,
                    order=order,
                    existing=own,
                )
            )
    if apply:
        if fingerprint != token:
            raise HttpError(409, "部门资料已变化，请重新预览后确认")
        if any(item["action"] == "REVIEW_REQUIRED" for item in plan):
            raise HttpError(409, "存在旧同名或已删除的初始化部门，请先核对，不自动合并")
        ids = {}
        for item in plan:
            if item["existing"]:
                row = item["existing"]
            else:
                row = save_department_profile(
                    actor,
                    dict(
                        name=item["name"],
                        company_id=company.pk,
                        parent_id=ids[item["parent_name"]] if item["parent_name"] else company.pk,
                        status="ACTIVE",
                        sort_order=item["order"],
                        remarks="按2.8.0确认结构初始化",
                        idempotency_key=item["key"],
                    ),
                )
            ids[item["name"]] = row.pk
    return dict(
        fingerprint=token,
        applied=apply,
        items=[
            dict(name=i["name"], parent_name=i["parent_name"], action=i["action"]) for i in plan
        ],
    )
