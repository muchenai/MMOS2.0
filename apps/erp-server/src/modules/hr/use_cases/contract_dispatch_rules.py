"""MMOS 2.18.0 合同多维发送规则、冲突拦截、宽规则遮蔽检测与模拟匹配用例。"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Any

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from ninja.errors import HttpError

from modules.audit import services as audit_services
from modules.iam import services as iam
from modules.organization.models import Organization, Position

from ..models import ContractDispatchRule, ContractTemplate, Person
from .employment_types import (
    employment_type_display,
    normalize_onboarding_employment_type,
)
from .onboarding_access import permits_contract_template_action

AUTO_DISPATCH_ALLOWED_EMPLOYMENT_TYPES: frozenset[str] = frozenset(
    {"FULL_TIME", "STUDENT_INTERN", "FORMER_INTERN"}
)

EMPLOYMENT_TYPE_OPTIONS: tuple[dict[str, str], ...] = (
    {"value": "FULL_TIME", "label": "全职"},
    {"value": "STUDENT_INTERN", "label": "在校实习生"},
    {"value": "FORMER_INTERN", "label": "往届实习生"},
    {"value": "PART_TIME_LABOR", "label": "兼职劳务"},
    {"value": "CONTRACTOR", "label": "外包/劳务"},
    {"value": "REEMPLOYED", "label": "返聘"},
)

_PAY_UNIT_LABELS = {
    "": "不限",
    "MONTHLY": "月薪",
    "DAILY": "日薪",
    "HOURLY": "时薪",
}


def _require_view(actor) -> None:
    if not permits_contract_template_action(actor, "hr.view_contract_templates"):
        raise PermissionDenied


def _require_manage(actor) -> None:
    if not permits_contract_template_action(actor, "hr.manage_contract_templates"):
        raise PermissionDenied


def _norm_int_list(values: list[int] | None) -> list[int]:
    return sorted({int(v) for v in (values or []) if int(v) > 0})


def _norm_str_list(values: list[str] | None, *, upper: bool = False) -> list[str]:
    cleaned: set[str] = set()
    for item in values or []:
        text = str(item or "").strip()
        if not text:
            continue
        cleaned.add(text.upper() if upper else text)
    return sorted(cleaned)


def _norm_decimal_str(value: Decimal | str | None) -> str | None:
    if value is None or value == "":
        return None
    dec = Decimal(str(value)).quantize(Decimal("0.01"))
    return f"{dec:.2f}"


def compute_condition_fingerprint(
    *,
    company_ids: list[int],
    employment_types: list[str],
    department_ids: list[int],
    position_ids: list[int],
    position_keywords: list[str],
    pay_unit: str,
    salary_min: Decimal | None,
    salary_max: Decimal | None,
) -> str:
    canonical = {
        "company_ids": _norm_int_list(company_ids),
        "employment_types": _norm_str_list(employment_types, upper=True),
        "department_ids": _norm_int_list(department_ids),
        "position_ids": _norm_int_list(position_ids),
        "position_keywords": sorted({kw.casefold() for kw in _norm_str_list(position_keywords)}),
        "pay_unit": (pay_unit or "").strip().upper(),
        "salary_min": _norm_decimal_str(salary_min),
        "salary_max": _norm_decimal_str(salary_max),
    }
    raw = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _validate_rule_business_constraints(
    *,
    scene: str,
    trigger_mode: str,
    is_enabled: bool,
    template: ContractTemplate,
    employment_types: list[str],
    salary_min: Decimal | None,
    salary_max: Decimal | None,
) -> None:
    if salary_min is not None and salary_min < 0:
        raise HttpError(422, "薪资区间下限不能为负数")
    if salary_max is not None and salary_max < 0:
        raise HttpError(422, "薪资区间上限不能为负数")
    if salary_min is not None and salary_max is not None and salary_min > salary_max:
        raise HttpError(422, "薪资区间下限不能大于上限")

    # AUTO_DISPATCH 允许用于入职/续签，且用工类型必须明确限定为全职、在校实习生或往届实习生
    if trigger_mode == ContractDispatchRule.TriggerMode.AUTO_DISPATCH:
        if scene not in {
            ContractDispatchRule.Scene.ONBOARDING,
            ContractDispatchRule.Scene.RENEWAL,
        }:
            raise HttpError(
                422,
                "自动发送（AUTO_DISPATCH）仅允许用于入职与续签场景，实习留任等场景必须人工确认发送",
            )
        if not employment_types:
            raise HttpError(
                422,
                "启用自动发送（AUTO_DISPATCH）必须明确限定为全职、在校实习生或往届实习生，禁止不限人群自动发送",
            )
        disallowed = [
            et
            for et in employment_types
            if _canonical_employment_type(et) not in AUTO_DISPATCH_ALLOWED_EMPLOYMENT_TYPES
        ]
        if disallowed:
            raise HttpError(
                422,
                f"自动发送（AUTO_DISPATCH）仅允许全职、在校实习生或往届实习生，包含不支持的类型（{'、'.join(disallowed)}），请改用人工预览确认发送",
            )

    if is_enabled and (
        template.status != ContractTemplate.Status.PUBLISHED or not template.current_version_id
    ):
        raise HttpError(
            422,
            "仅允许绑定状态为「已发布」且存在有效版本的合同模板后启用发送规则",
        )


def _set_covers(broader: list[Any], narrower: list[Any]) -> bool:
    """Return True if broader condition covers every value matched by narrower."""

    if not broader:
        return True
    if not narrower:
        return False
    return set(narrower).issubset(set(broader))


def _keywords_cover(broader: list[str], narrower: list[str]) -> bool:
    if not broader:
        return True
    if not narrower:
        return False
    b_low = [k.casefold() for k in broader]
    n_low = [k.casefold() for k in narrower]
    return all(any(bk in nk for bk in b_low) for nk in n_low)


def _salary_covers(
    b_min: Decimal | None,
    b_max: Decimal | None,
    n_min: Decimal | None,
    n_max: Decimal | None,
) -> bool:
    if b_min is not None and (n_min is None or n_min < b_min):
        return False
    return not (b_max is not None and (n_max is None or n_max > b_max))


def _rule_shadows(broader: ContractDispatchRule, narrower: ContractDispatchRule) -> bool:
    """Return True if an earlier-evaluated rule `broader` completely shadows `narrower`."""

    if broader.scene != narrower.scene or broader.pk == narrower.pk:
        return False
    if (broader.priority, broader.pk) >= (narrower.priority, narrower.pk):
        return False
    if not _set_covers(broader.company_ids or [], narrower.company_ids or []):
        return False
    if not _set_covers(
        [str(x).upper() for x in (broader.employment_types or [])],
        [str(x).upper() for x in (narrower.employment_types or [])],
    ):
        return False
    if not _set_covers(broader.department_ids or [], narrower.department_ids or []):
        return False
    if not _set_covers(broader.position_ids or [], narrower.position_ids or []):
        return False
    if not _keywords_cover(broader.position_keywords or [], narrower.position_keywords or []):
        return False
    if broader.pay_unit and broader.pay_unit != narrower.pay_unit:
        return False
    return _salary_covers(
        broader.salary_min,
        broader.salary_max,
        narrower.salary_min,
        narrower.salary_max,
    )


def detect_shadow_warnings(
    rules: list[ContractDispatchRule],
) -> list[dict[str, Any]]:
    enabled_rules = sorted(
        [r for r in rules if r.is_enabled],
        key=lambda r: (r.scene, r.priority, r.pk),
    )
    warnings: list[dict[str, Any]] = []
    for idx, later in enumerate(enabled_rules):
        for earlier in enabled_rules[:idx]:
            if _rule_shadows(earlier, later):
                warnings.append(
                    {
                        "shadowed_rule_id": later.pk,
                        "shadowed_rule_name": later.name,
                        "shadowed_priority": later.priority,
                        "by_rule_id": earlier.pk,
                        "by_rule_name": earlier.name,
                        "by_priority": earlier.priority,
                        "message": (
                            f"规则「{later.name}」（优先级 {later.priority}）"
                            f"被更宽泛且优先级更高的规则「{earlier.name}」"
                            f"（优先级 {earlier.priority}）完全遮蔽，可能永远不会被命中"
                        ),
                    }
                )
    return warnings


def _build_condition_summary(
    rule: ContractDispatchRule,
    *,
    company_map: dict[int, str],
    dept_map: dict[int, str],
    pos_map: dict[int, str],
) -> str:
    parts: list[str] = []
    if rule.company_ids:
        names = [company_map.get(cid, f"#{cid}") for cid in rule.company_ids]
        parts.append("公司=" + "/".join(names))
    if rule.employment_types:
        labels = [employment_type_display(et)[1] for et in rule.employment_types]
        parts.append("用工=" + "/".join(labels))
    if rule.department_ids:
        names = [dept_map.get(did, f"#{did}") for did in rule.department_ids]
        parts.append("部门=" + "/".join(names))
    if rule.position_ids:
        names = [pos_map.get(pid, f"#{pid}") for pid in rule.position_ids]
        parts.append("岗位=" + "/".join(names))
    if rule.position_keywords:
        parts.append("岗位词=" + "/".join(rule.position_keywords))
    if rule.pay_unit:
        parts.append("计薪=" + _PAY_UNIT_LABELS.get(rule.pay_unit, rule.pay_unit))
    if rule.salary_min is not None or rule.salary_max is not None:
        lo = str(rule.salary_min) if rule.salary_min is not None else "不限"
        hi = str(rule.salary_max) if rule.salary_max is not None else "不限"
        parts.append(f"薪资=[{lo}, {hi}]")
    return "；".join(parts) if parts else "通用兜底规则（不限维度条件）"


def _reference_maps():
    companies = [
        {
            "id": row["organization_id"],
            "name": row["organization_name"],
            "code": row["organization_code"],
        }
        for row in Organization.objects.filter(organization_type="COMPANY")
        .order_by("organization_id")
        .values("organization_id", "organization_name", "organization_code")
    ]
    departments = [
        {
            "id": row["organization_id"],
            "name": row["organization_name"],
            "code": row["organization_code"],
        }
        for row in Organization.objects.filter(organization_type="DEPARTMENT")
        .order_by("organization_id")
        .values("organization_id", "organization_name", "organization_code")
    ]
    positions = [
        {
            "id": row["position_id"],
            "name": row["position_name"],
            "code": row["position_code"],
        }
        for row in Position.objects.order_by("position_id").values(
            "position_id", "position_name", "position_code"
        )
    ]
    return (
        {c["id"]: c["name"] for c in companies},
        {d["id"]: d["name"] for d in departments},
        {p["id"]: p["name"] for p in positions},
        companies,
        departments,
        positions,
    )


def _serialize_rule(
    rule: ContractDispatchRule,
    *,
    names: dict[int, str],
    company_map: dict[int, str],
    dept_map: dict[int, str],
    pos_map: dict[int, str],
    all_warnings: list[dict[str, Any]],
) -> dict[str, Any]:
    rule_warnings = [w for w in all_warnings if w["shadowed_rule_id"] == rule.pk]
    return {
        "id": rule.pk,
        "name": rule.name,
        "scene": rule.scene,
        "trigger_mode": rule.trigger_mode,
        "priority": rule.priority,
        "is_enabled": bool(rule.is_enabled),
        "template_id": rule.template_id,
        "template_code": rule.template.code,
        "template_name": rule.template.name,
        "template_status": rule.template.status,
        "template_current_version_no": (
            rule.template.current_version.version_no if rule.template.current_version_id else None
        ),
        "template_ids_reserved": list(rule.template_ids_reserved or []),
        "company_ids": list(rule.company_ids or []),
        "company_names": [company_map.get(cid, f"#{cid}") for cid in (rule.company_ids or [])],
        "employment_types": list(rule.employment_types or []),
        "department_ids": list(rule.department_ids or []),
        "department_names": [dept_map.get(did, f"#{did}") for did in (rule.department_ids or [])],
        "position_ids": list(rule.position_ids or []),
        "position_names": [pos_map.get(pid, f"#{pid}") for pid in (rule.position_ids or [])],
        "position_keywords": list(rule.position_keywords or []),
        "pay_unit": rule.pay_unit or "",
        "salary_min": str(rule.salary_min) if rule.salary_min is not None else None,
        "salary_max": str(rule.salary_max) if rule.salary_max is not None else None,
        "condition_fingerprint": rule.condition_fingerprint,
        "condition_summary": _build_condition_summary(
            rule, company_map=company_map, dept_map=dept_map, pos_map=pos_map
        ),
        "shadow_warnings": rule_warnings,
        "updated_by_name": (
            names.get(rule.updated_by_id or rule.created_by_id, "—")
            if (rule.updated_by_id or rule.created_by_id)
            else "—"
        ),
        "created_at": rule.created_at,
        "updated_at": rule.updated_at,
    }


def list_contract_dispatch_rules(
    actor,
    *,
    scene: str | None = None,
    is_enabled: bool | None = None,
    template_id: int | None = None,
) -> dict[str, Any]:
    _require_view(actor)
    all_rules = list(
        ContractDispatchRule.objects.select_related(
            "template", "template__current_version"
        ).order_by("priority", "id")
    )
    all_warnings = detect_shadow_warnings(all_rules)

    filtered = all_rules
    if scene:
        sc = scene.strip().upper()
        filtered = [r for r in filtered if r.scene == sc]
    if is_enabled is not None:
        filtered = [r for r in filtered if bool(r.is_enabled) is is_enabled]
    if template_id is not None:
        filtered = [r for r in filtered if r.template_id == template_id]

    user_ids = {
        uid for r in filtered for uid in (r.updated_by_id, r.created_by_id) if uid is not None
    }
    names = iam.user_display_names(user_ids)
    company_map, dept_map, pos_map, companies, departments, positions = _reference_maps()
    templates = list(
        ContractTemplate.objects.order_by("code").values("id", "name", "code", "status")
    )

    filtered_ids = {r.pk for r in filtered}
    scoped_warnings = [w for w in all_warnings if w["shadowed_rule_id"] in filtered_ids]

    return {
        "total": len(filtered),
        "items": [
            _serialize_rule(
                r,
                names=names,
                company_map=company_map,
                dept_map=dept_map,
                pos_map=pos_map,
                all_warnings=all_warnings,
            )
            for r in filtered
        ],
        "shadow_warnings": scoped_warnings,
        "company_options": [
            {"id": c["id"], "name": c["name"], "code": c["code"] or "", "extra": ""}
            for c in companies
        ],
        "department_options": [
            {"id": d["id"], "name": d["name"], "code": d["code"] or "", "extra": ""}
            for d in departments
        ],
        "position_options": [
            {"id": p["id"], "name": p["name"], "code": p["code"] or "", "extra": ""}
            for p in positions
        ],
        "template_options": [
            {
                "id": t["id"],
                "name": t["name"],
                "code": t["code"],
                "extra": t["status"],
            }
            for t in templates
        ],
        "employment_type_options": list(EMPLOYMENT_TYPE_OPTIONS),
    }


def _check_enabled_conflict(
    *,
    scene: str,
    condition_fingerprint: str,
    priority: int,
    exclude_rule_id: int | None = None,
) -> None:
    qs = ContractDispatchRule.objects.filter(
        scene=scene,
        condition_fingerprint=condition_fingerprint,
        priority=priority,
        is_enabled=True,
    )
    if exclude_rule_id is not None:
        qs = qs.exclude(pk=exclude_rule_id)
    conflict = qs.first()
    if conflict is not None:
        raise HttpError(
            409,
            f"与已启用规则「{conflict.name}」存在同场景、同条件、同优先级（{priority}）冲突，请调整优先级或先停用冲突规则",
        )


def _rule_detail_dict(rule_id: int) -> dict[str, Any]:
    all_rules = list(
        ContractDispatchRule.objects.select_related(
            "template", "template__current_version"
        ).order_by("priority", "id")
    )
    target = next((r for r in all_rules if r.pk == rule_id), None)
    if target is None:
        raise HttpError(404, "发送规则不存在")
    all_warnings = detect_shadow_warnings(all_rules)
    names = iam.user_display_names(
        [uid for uid in (target.updated_by_id, target.created_by_id) if uid is not None]
    )
    company_map, dept_map, pos_map, *_ = _reference_maps()
    return _serialize_rule(
        target,
        names=names,
        company_map=company_map,
        dept_map=dept_map,
        pos_map=pos_map,
        all_warnings=all_warnings,
    )


def create_contract_dispatch_rule(actor, payload: dict[str, Any]) -> dict[str, Any]:
    _require_manage(actor)
    template = (
        ContractTemplate.objects.select_related("current_version")
        .filter(pk=payload["template_id"])
        .first()
    )
    if template is None:
        raise HttpError(404, "绑定的合同模板不存在")

    company_ids = _norm_int_list(payload.get("company_ids"))
    employment_types = _norm_str_list(payload.get("employment_types"), upper=True)
    department_ids = _norm_int_list(payload.get("department_ids"))
    position_ids = _norm_int_list(payload.get("position_ids"))
    position_keywords = _norm_str_list(payload.get("position_keywords"))
    pay_unit = (payload.get("pay_unit") or "").strip().upper()
    salary_min = payload.get("salary_min")
    salary_max = payload.get("salary_max")

    _validate_rule_business_constraints(
        scene=payload["scene"],
        trigger_mode=payload["trigger_mode"],
        is_enabled=bool(payload.get("is_enabled", False)),
        template=template,
        employment_types=employment_types,
        salary_min=salary_min,
        salary_max=salary_max,
    )
    fingerprint = compute_condition_fingerprint(
        company_ids=company_ids,
        employment_types=employment_types,
        department_ids=department_ids,
        position_ids=position_ids,
        position_keywords=position_keywords,
        pay_unit=pay_unit,
        salary_min=salary_min,
        salary_max=salary_max,
    )

    try:
        with transaction.atomic():
            if payload.get("is_enabled"):
                _check_enabled_conflict(
                    scene=payload["scene"],
                    condition_fingerprint=fingerprint,
                    priority=payload["priority"],
                )
            rule = ContractDispatchRule.objects.create(
                name=payload["name"].strip(),
                scene=payload["scene"],
                trigger_mode=payload["trigger_mode"],
                priority=payload["priority"],
                is_enabled=bool(payload.get("is_enabled", False)),
                template=template,
                company_ids=company_ids,
                employment_types=employment_types,
                department_ids=department_ids,
                position_ids=position_ids,
                position_keywords=position_keywords,
                pay_unit=pay_unit,
                salary_min=salary_min,
                salary_max=salary_max,
                condition_fingerprint=fingerprint,
                created_by=actor,
                updated_by=actor,
            )
            audit_services.record_business_operation(
                actor=actor,
                action="contract_dispatch_rule.created",
                object_type="contract_dispatch_rule",
                object_id=str(rule.pk),
                after={
                    "name": rule.name,
                    "scene": rule.scene,
                    "trigger_mode": rule.trigger_mode,
                    "priority": rule.priority,
                    "is_enabled": rule.is_enabled,
                    "template_id": rule.template_id,
                    "condition_fingerprint": rule.condition_fingerprint,
                },
            )
    except IntegrityError:
        raise HttpError(409, "同场景、同条件、同优先级已存在启用规则，请调整优先级后重试") from None

    return _rule_detail_dict(rule.pk)


def update_contract_dispatch_rule(actor, rule_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    _require_manage(actor)
    rule = ContractDispatchRule.objects.select_related("template").filter(pk=rule_id).first()
    if rule is None:
        raise HttpError(404, "发送规则不存在")

    template = rule.template
    if payload.get("template_id") is not None:
        template = (
            ContractTemplate.objects.select_related("current_version")
            .filter(pk=payload["template_id"])
            .first()
        )
        if template is None:
            raise HttpError(404, "绑定的合同模板不存在")

    scene = payload.get("scene") or rule.scene
    trigger_mode = payload.get("trigger_mode") or rule.trigger_mode
    priority = payload["priority"] if payload.get("priority") is not None else rule.priority
    is_enabled = (
        bool(payload["is_enabled"])
        if payload.get("is_enabled") is not None
        else bool(rule.is_enabled)
    )
    company_ids = (
        _norm_int_list(payload["company_ids"])
        if payload.get("company_ids") is not None
        else list(rule.company_ids or [])
    )
    employment_types = (
        _norm_str_list(payload["employment_types"], upper=True)
        if payload.get("employment_types") is not None
        else list(rule.employment_types or [])
    )
    department_ids = (
        _norm_int_list(payload["department_ids"])
        if payload.get("department_ids") is not None
        else list(rule.department_ids or [])
    )
    position_ids = (
        _norm_int_list(payload["position_ids"])
        if payload.get("position_ids") is not None
        else list(rule.position_ids or [])
    )
    position_keywords = (
        _norm_str_list(payload["position_keywords"])
        if payload.get("position_keywords") is not None
        else list(rule.position_keywords or [])
    )
    pay_unit = (
        (payload["pay_unit"] or "").strip().upper()
        if payload.get("pay_unit") is not None
        else (rule.pay_unit or "")
    )
    salary_min = (
        None
        if payload.get("clear_salary_min")
        else (payload["salary_min"] if payload.get("salary_min") is not None else rule.salary_min)
    )
    salary_max = (
        None
        if payload.get("clear_salary_max")
        else (payload["salary_max"] if payload.get("salary_max") is not None else rule.salary_max)
    )

    _validate_rule_business_constraints(
        scene=scene,
        trigger_mode=trigger_mode,
        is_enabled=is_enabled,
        template=template,
        employment_types=employment_types,
        salary_min=salary_min,
        salary_max=salary_max,
    )
    fingerprint = compute_condition_fingerprint(
        company_ids=company_ids,
        employment_types=employment_types,
        department_ids=department_ids,
        position_ids=position_ids,
        position_keywords=position_keywords,
        pay_unit=pay_unit,
        salary_min=salary_min,
        salary_max=salary_max,
    )

    try:
        with transaction.atomic():
            locked = ContractDispatchRule.objects.select_for_update().get(pk=rule_id)
            before = {
                "name": locked.name,
                "scene": locked.scene,
                "trigger_mode": locked.trigger_mode,
                "priority": locked.priority,
                "is_enabled": locked.is_enabled,
                "template_id": locked.template_id,
                "condition_fingerprint": locked.condition_fingerprint,
            }
            if is_enabled:
                _check_enabled_conflict(
                    scene=scene,
                    condition_fingerprint=fingerprint,
                    priority=priority,
                    exclude_rule_id=locked.pk,
                )
            if payload.get("name") is not None:
                locked.name = payload["name"].strip()
            locked.scene = scene
            locked.trigger_mode = trigger_mode
            locked.priority = priority
            locked.is_enabled = is_enabled
            locked.template = template
            locked.company_ids = company_ids
            locked.employment_types = employment_types
            locked.department_ids = department_ids
            locked.position_ids = position_ids
            locked.position_keywords = position_keywords
            locked.pay_unit = pay_unit
            locked.salary_min = salary_min
            locked.salary_max = salary_max
            locked.condition_fingerprint = fingerprint
            locked.updated_by = actor
            locked.save()
            audit_services.record_business_operation(
                actor=actor,
                action="contract_dispatch_rule.updated",
                object_type="contract_dispatch_rule",
                object_id=str(locked.pk),
                before=before,
                after={
                    "name": locked.name,
                    "scene": locked.scene,
                    "trigger_mode": locked.trigger_mode,
                    "priority": locked.priority,
                    "is_enabled": locked.is_enabled,
                    "template_id": locked.template_id,
                    "condition_fingerprint": locked.condition_fingerprint,
                },
            )
    except IntegrityError:
        raise HttpError(409, "同场景、同条件、同优先级已存在启用规则，请调整优先级后重试") from None

    return _rule_detail_dict(rule_id)


def toggle_contract_dispatch_rule(
    actor, rule_id: int, *, is_enabled: bool, reason: str = ""
) -> dict[str, Any]:
    _require_manage(actor)
    try:
        with transaction.atomic():
            locked = (
                ContractDispatchRule.objects.select_for_update(of=("self",))
                .select_related("template", "template__current_version")
                .filter(pk=rule_id)
                .first()
            )
            if locked is None:
                raise HttpError(404, "发送规则不存在")
            before = {"is_enabled": locked.is_enabled}
            if is_enabled:
                _validate_rule_business_constraints(
                    scene=locked.scene,
                    trigger_mode=locked.trigger_mode,
                    is_enabled=True,
                    template=locked.template,
                    employment_types=list(locked.employment_types or []),
                    salary_min=locked.salary_min,
                    salary_max=locked.salary_max,
                )
                _check_enabled_conflict(
                    scene=locked.scene,
                    condition_fingerprint=locked.condition_fingerprint,
                    priority=locked.priority,
                    exclude_rule_id=locked.pk,
                )
            locked.is_enabled = bool(is_enabled)
            locked.updated_by = actor
            locked.save(update_fields=["is_enabled", "updated_by", "updated_at"])
            audit_services.record_business_operation(
                actor=actor,
                action="contract_dispatch_rule.toggled",
                object_type="contract_dispatch_rule",
                object_id=str(locked.pk),
                before=before,
                after={"is_enabled": locked.is_enabled},
                reason=(reason or "").strip()[:500],
            )
    except IntegrityError:
        raise HttpError(409, "同场景、同条件、同优先级已存在启用规则，无法启用") from None
    return _rule_detail_dict(rule_id)


def _department_ancestor_ids(department_id: int | None) -> set[int]:
    if not department_id:
        return set()
    all_parents = dict(Organization.objects.values_list("organization_id", "parent_id"))
    ancestors: set[int] = set()
    cur = department_id
    while cur and cur not in ancestors:
        ancestors.add(cur)
        cur = all_parents.get(cur)
    return ancestors


def _require_person_visible_for_simulate(actor, person_id: int) -> Person:
    """Strict isolation guard: template config admins cannot read person data via /simulate."""

    if iam.business_permissions_enabled():
        if iam.business_permission_scope(actor, "hr.view_people") == "none":
            raise PermissionDenied
        scope = iam.business_object_scope(actor, "hr.view_people")
        person = (
            Person.objects.select_related("company", "organization", "position")
            .filter(scope.people_filter(), pk=person_id)
            .first()
        )
    else:
        if not (actor.has_perm("hr.manage_people") or actor.has_perm("hr.view_people")):
            raise PermissionDenied
        person = (
            Person.objects.select_related("company", "organization", "position")
            .filter(pk=person_id)
            .first()
        )
    if person is None:
        raise HttpError(404, "人员不存在或无权查看该人员")
    return person


def _canonical_employment_type(value: str | None) -> str:
    raw = (value or "").strip()
    if not raw:
        return ""
    return normalize_onboarding_employment_type(raw) or raw.upper()


def _evaluate_rule(
    rule: ContractDispatchRule,
    *,
    company_id: int | None,
    employment_type: str,
    department_ancestors: set[int],
    position_id: int | None,
    position_name: str,
    pay_unit: str,
    salary_amount: Decimal | None,
) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    ok = True

    if rule.company_ids:
        if company_id in rule.company_ids:
            reasons.append("公司主体命中")
        else:
            ok = False
            reasons.append("公司主体不匹配")

    if rule.employment_types:
        et_canonical = _canonical_employment_type(employment_type)
        rule_types = {_canonical_employment_type(str(x)) for x in rule.employment_types if x}
        if et_canonical and et_canonical in rule_types:
            reasons.append("用工类型命中")
        else:
            ok = False
            reasons.append("用工类型不匹配")

    if rule.department_ids:
        if department_ancestors & set(rule.department_ids):
            reasons.append("部门（含上级部门）命中")
        else:
            ok = False
            reasons.append("部门不匹配")

    if rule.position_ids:
        if position_id in rule.position_ids:
            reasons.append("指定岗位命中")
        else:
            ok = False
            reasons.append("指定岗位不匹配")

    if rule.position_keywords:
        pname = (position_name or "").strip().casefold()
        if pname and any(kw.casefold() in pname for kw in rule.position_keywords):
            reasons.append("岗位关键词命中")
        else:
            ok = False
            reasons.append("岗位关键词不匹配")

    if rule.pay_unit:
        if (pay_unit or "").strip().upper() == rule.pay_unit:
            reasons.append("计薪方式命中")
        else:
            ok = False
            reasons.append("计薪方式不匹配")

    if rule.salary_min is not None or rule.salary_max is not None:
        if salary_amount is None:
            ok = False
            reasons.append("缺少薪资金额，无法校验区间")
        else:
            in_min = rule.salary_min is None or salary_amount >= rule.salary_min
            in_max = rule.salary_max is None or salary_amount <= rule.salary_max
            if in_min and in_max:
                reasons.append("薪资区间命中")
            else:
                ok = False
                reasons.append("薪资不在规则区间内")

    if not reasons:
        reasons.append("通用兜底命中")
    return ok, reasons


def simulate_contract_dispatch_rule(actor, payload: dict[str, Any]) -> dict[str, Any]:
    _require_view(actor)
    scene = payload["scene"]
    company_id = payload.get("company_id")
    employment_type = _canonical_employment_type(payload.get("employment_type"))
    department_id = payload.get("department_id")
    position_id = payload.get("position_id")
    position_name = (payload.get("position_name") or "").strip()
    pay_unit = (payload.get("pay_unit") or "").strip().upper()
    salary_amount = payload.get("salary_amount")

    person_id = payload.get("person_id")
    if person_id is not None:
        person = _require_person_visible_for_simulate(actor, person_id)
        if company_id is None:
            company_id = person.company_id
        if not employment_type:
            employment_type = _canonical_employment_type(person.employment_type)
        if department_id is None:
            department_id = person.organization_id
        if position_id is None:
            position_id = person.position_id
        if not position_name and person.position_id:
            position_name = person.position.position_name
    elif position_id is not None and not position_name:
        pos = (
            Position.objects.filter(pk=position_id).values_list("position_name", flat=True).first()
        )
        if pos:
            position_name = pos

    dept_ancestors = _department_ancestor_ids(department_id)

    rules = list(
        ContractDispatchRule.objects.select_related("template", "template__current_version")
        .filter(
            scene=scene,
            is_enabled=True,
            template__status=ContractTemplate.Status.PUBLISHED,
            template__current_version__isnull=False,
        )
        .order_by("priority", "id")
    )
    shadow_warnings = detect_shadow_warnings(rules)

    candidates: list[dict[str, Any]] = []
    winner: ContractDispatchRule | None = None
    for rule in rules:
        matched, reasons = _evaluate_rule(
            rule,
            company_id=company_id,
            employment_type=employment_type,
            department_ancestors=dept_ancestors,
            position_id=position_id,
            position_name=position_name,
            pay_unit=pay_unit,
            salary_amount=salary_amount,
        )
        selected = False
        if matched and winner is None:
            winner = rule
            selected = True
        candidates.append(
            {
                "rule_id": rule.pk,
                "rule_name": rule.name,
                "priority": rule.priority,
                "trigger_mode": rule.trigger_mode,
                "template_id": rule.template_id,
                "template_name": rule.template.name,
                "template_version_no": (
                    rule.template.current_version.version_no
                    if rule.template.current_version_id
                    else None
                ),
                "matched": matched,
                "selected": selected,
                "reasons": reasons,
            }
        )

    return {
        "scene": scene,
        "status": "MATCHED" if winner is not None else "UNMATCHED",
        "matched": winner is not None,
        "input_summary": {
            "person_id": person_id,
            "company_id": company_id,
            "employment_type": employment_type,
            "department_id": department_id,
            "position_id": position_id,
            "position_name": position_name,
            "pay_unit": pay_unit,
            "salary_amount": str(salary_amount) if salary_amount is not None else None,
        },
        "matched_rule_id": winner.pk if winner else None,
        "matched_rule_name": winner.name if winner else None,
        "trigger_mode": winner.trigger_mode if winner else None,
        "locked_template_id": winner.template_id if winner else None,
        "locked_template_code": winner.template.code if winner else None,
        "locked_template_name": winner.template.name if winner else None,
        "locked_template_version_id": winner.template.current_version_id if winner else None,
        "locked_template_version_no": (
            winner.template.current_version.version_no
            if winner and winner.template.current_version_id
            else None
        ),
        "candidates": candidates,
        "shadow_warnings": shadow_warnings,
    }
