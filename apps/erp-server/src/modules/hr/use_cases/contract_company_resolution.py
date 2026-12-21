"""MMOS 2.18.0 §1.3 合同期间主体与用章反查引擎及模板固定落款一致性硬校验。

核心红线：
- 按事件类型与业务期间对应的有效主合同严格反查甲方、落款与公章；
- 严格忽略保密/竞业/解除/专项确认等非主合同；
- 提前签完但尚未生效（starts_on > as_of_date）的新主合同不得提前改变当前主体；
- 同期命中多份不同公司主合同返回 AMBIGUOUS_COMPANY，无依据返回 MISSING_COMPANY；
- 严禁回退默认母公司公章或人员当前档案公司；
- 模板正文包含与解析甲方不符的其他已配置公司全称时，一律 SIGNATURE_COMPANY_MISMATCH 硬拦截。
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from django.core.files.storage import default_storage
from django.db.models import Q

from modules.organization.models import Organization

from ..models import ContractSigningEntityConfig, ContractTemplateVersion, EmploymentContract
from .contract_docx_render import _extract_docx_all_text
from .contract_exit import SIGNED_STATES, is_main_contract
from .employment_types import scheduling_employment_category

EVENT_FIRST_SIGN = "FIRST_SIGN"
EVENT_PART_TIME_EXCEPTION = "PART_TIME_EXCEPTION"
EVENT_IN_SERVICE = "IN_SERVICE"
EVENT_SAME_COMPANY_RENEWAL = "SAME_COMPANY_RENEWAL"
EVENT_CROSS_COMPANY_RESIGN = "CROSS_COMPANY_RESIGN"
EVENT_RESIGNATION_CERT = "RESIGNATION_CERT"
EVENT_SCHOOL_DOC = "SCHOOL_DOC"

VALID_COMPANY_RESOLUTION_EVENTS = frozenset(
    {
        EVENT_FIRST_SIGN,
        EVENT_PART_TIME_EXCEPTION,
        EVENT_IN_SERVICE,
        EVENT_SAME_COMPANY_RENEWAL,
        EVENT_CROSS_COMPANY_RESIGN,
        EVENT_RESIGNATION_CERT,
        EVENT_SCHOOL_DOC,
    }
)

_PLACEHOLDER_STRIP_RE = re.compile(r"\{\{.*?\}\}", re.DOTALL)


def _read_iso_date(raw: Any) -> date | None:
    if isinstance(raw, date):
        return raw
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _effective_contract_facts(contract: EmploymentContract) -> dict[str, Any]:
    details = contract.details if isinstance(contract.details, dict) else {}
    overrides = details.get("ledger_correction")
    if not isinstance(overrides, dict):
        return details
    merged = {**details}
    for key in (
        "contract_number",
        "contract_type",
        "contract_form",
        "affiliation",
        "signed_at",
        "company_id",
        "contract_category",
    ):
        if key in overrides and overrides[key] is not None:
            merged[key] = overrides[key]
    base_terms = details.get("terms") if isinstance(details.get("terms"), dict) else {}
    corr_terms = overrides.get("terms") if isinstance(overrides.get("terms"), dict) else {}
    merged["terms"] = {**base_terms, **corr_terms}
    return merged


def _is_signed_contract(facts: dict[str, Any]) -> bool:
    return (
        facts.get("state") in SIGNED_STATES
        or facts.get("signing_status") == "signed"
        or bool(facts.get("signed_at"))
    )


def _extract_contract_company_id(
    facts: dict[str, Any],
    *,
    entity_cfg_company_map: dict[int, int],
    company_name_to_id: dict[str, int],
) -> int | None:
    raw_cid = facts.get("company_id")
    if isinstance(raw_cid, int) and raw_cid > 0:
        return raw_cid
    if isinstance(raw_cid, str) and raw_cid.strip().isdigit():
        return int(raw_cid.strip())
    cfg_id = facts.get("signing_entity_config_id")
    if isinstance(cfg_id, int) and cfg_id in entity_cfg_company_map:
        return entity_cfg_company_map[cfg_id]
    # 历史补录台账若仅登记了精确公司全称在 affiliation 中，可按精确全称反查（绝不模糊猜公司）
    affiliation = str(facts.get("affiliation") or "").strip()
    if affiliation and affiliation in company_name_to_id:
        return company_name_to_id[affiliation]
    return None


def _contract_effective_period(facts: dict[str, Any]) -> tuple[date | None, date | None]:
    """Return (starts_on, effective_last_active_day) for a signed contract."""

    terms = facts.get("terms") if isinstance(facts.get("terms"), dict) else {}
    starts_on = _read_iso_date(terms.get("starts_on"))
    ends_on = _read_iso_date(terms.get("ends_on"))
    termination_on = _read_iso_date(terms.get("termination_effective_on"))
    replacement_on = _read_iso_date(terms.get("replacement_effective_on"))

    effective_end = ends_on
    # 终止生效日 / 替代生效日于当日 00:00 生效，原合同最后有效日为前一日
    for cutoff in (termination_on, replacement_on):
        if cutoff is not None:
            last_day = cutoff - timedelta(days=1)
            if effective_end is None or last_day < effective_end:
                effective_end = last_day
    return starts_on, effective_end


def _period_covers_date(
    starts_on: date | None,
    effective_end: date | None,
    target_date: date,
) -> bool:
    if starts_on is None:
        return False
    if target_date < starts_on:
        return False
    return not (effective_end is not None and target_date > effective_end)


def _periods_overlap(
    s1: date | None,
    e1: date | None,
    s2: date | None,
    e2: date | None,
) -> bool:
    if s1 is None:
        return False
    if s2 is not None and e1 is not None and e1 < s2:
        return False
    return not (e2 is not None and s1 > e2)


def _is_intern_main_contract(facts: dict[str, Any]) -> bool:
    ctype = str(facts.get("contract_type") or "")
    if "实习" in ctype:
        return True
    emp_snap = str(facts.get("employment_type_snapshot") or "")
    return scheduling_employment_category(emp_snap) == "INTERN"


def _entity_config_is_ready(cfg: ContractSigningEntityConfig | None) -> bool:
    return bool(
        cfg is not None
        and cfg.is_enabled
        and cfg.silent_sign_enabled
        and (cfg.fadada_corp_open_id or "").strip()
        and (cfg.default_seal_id or "").strip()
    )


def _load_person_signed_main_contracts(person_id: int) -> list[dict[str, Any]]:
    contracts = list(
        EmploymentContract.objects.filter(status="ACTIVE")
        .filter(
            Q(details__person_id=person_id)
            | Q(details__person_id=str(person_id))
            | Q(details__personId=person_id)
        )
        .order_by("pk")
    )
    cfg_map = dict(ContractSigningEntityConfig.objects.values_list("id", "company_id"))
    company_name_to_id = {
        name.strip(): cid
        for cid, name in Organization.objects.values_list("organization_id", "organization_name")
        if name and name.strip()
    }

    rows: list[dict[str, Any]] = []
    for contract in contracts:
        raw_det = contract.details if isinstance(contract.details, dict) else {}
        if raw_det.get("ledger_deleted") is True:
            continue
        stored_pid = raw_det.get("person_id", raw_det.get("personId"))
        if stored_pid != person_id and str(stored_pid) != str(person_id):
            continue
        facts = _effective_contract_facts(contract)
        if not _is_signed_contract(facts):
            continue
        if is_main_contract(facts) is not True:
            continue
        starts_on, effective_end = _contract_effective_period(facts)
        cid = _extract_contract_company_id(
            facts,
            entity_cfg_company_map=cfg_map,
            company_name_to_id=company_name_to_id,
        )
        rows.append(
            {
                "contract": contract,
                "contract_id": contract.pk,
                "facts": facts,
                "company_id": cid,
                "starts_on": starts_on,
                "effective_end": effective_end,
                "is_intern": _is_intern_main_contract(facts),
            }
        )
    return rows


def _company_meta(
    company_id: int | None,
    *,
    require_signing_entity: bool = False,
) -> tuple[Organization | None, ContractSigningEntityConfig | None, str | None]:
    if company_id is None:
        return None, None, "MISSING_COMPANY"
    org = Organization.objects.filter(pk=company_id).first()
    if org is None:
        return None, None, "MISSING_COMPANY"
    cfg = (
        ContractSigningEntityConfig.objects.select_related("company")
        .filter(company_id=company_id)
        .first()
    )
    if require_signing_entity and not _entity_config_is_ready(cfg):
        return org, cfg, "SIGNING_ENTITY_NOT_READY"
    return org, cfg, None


def resolve_contract_company_for_event(
    person_id: int | None,
    *,
    event_type: str,
    as_of_date: date,
    period_start: date | None = None,
    period_end: date | None = None,
    explicit_company_id: int | None = None,
    source_contract_id: int | None = None,
    require_signing_entity: bool = False,
) -> dict[str, Any]:
    """按 §1.3 规则反查合同/证明期间对应的唯一签约主体公司，严禁回退默认母公司或人员档案公司。"""

    event = str(event_type or "").strip().upper()
    if event not in VALID_COMPANY_RESOLUTION_EVENTS:
        return {
            "ok": False,
            "error_code": "INVALID_EVENT_TYPE",
            "error_message": f"不支持的主体反查事件类型：{event}",
            "company_id": None,
            "company_name": "",
            "signing_entity_config_id": None,
            "source_contract_id": None,
            "candidate_company_ids": [],
        }

    # 1) 首签与纯兼职例外：仅认本次拟签已确认的甲方 company_id，缺则阻断
    if event in {EVENT_FIRST_SIGN, EVENT_PART_TIME_EXCEPTION}:
        org, cfg, err = _company_meta(
            explicit_company_id,
            require_signing_entity=require_signing_entity,
        )
        if err == "MISSING_COMPANY" or org is None:
            return {
                "ok": False,
                "error_code": "MISSING_COMPANY",
                "error_message": "缺少已确认的签约主体公司，无法确定合同甲方（严禁回退默认母公司）",
                "company_id": None,
                "company_name": "",
                "signing_entity_config_id": None,
                "source_contract_id": None,
                "candidate_company_ids": [],
            }
        if err == "SIGNING_ENTITY_NOT_READY":
            return {
                "ok": False,
                "error_code": "SIGNING_ENTITY_NOT_READY",
                "error_message": (
                    f"签约主体「{org.organization_name}」未启用法大大电子签或未授权静默盖章"
                    "（严禁借用其他公司或母公司公章）"
                ),
                "company_id": org.pk,
                "company_name": org.organization_name,
                "signing_entity_config_id": cfg.pk if cfg else None,
                "source_contract_id": None,
                "candidate_company_ids": [org.pk],
            }
        return {
            "ok": True,
            "error_code": "",
            "error_message": "",
            "company_id": org.pk,
            "company_name": org.organization_name,
            "signing_entity_config_id": cfg.pk if cfg else None,
            "source_contract_id": None,
            "candidate_company_ids": [org.pk],
        }

    if not isinstance(person_id, int) or person_id <= 0:
        return {
            "ok": False,
            "error_code": "MISSING_COMPANY",
            "error_message": "缺少人员信息，无法反查有效主合同签约主体",
            "company_id": None,
            "company_name": "",
            "signing_entity_config_id": None,
            "source_contract_id": None,
            "candidate_company_ids": [],
        }

    main_rows = _load_person_signed_main_contracts(person_id)

    def _resolve_unique_from_rows(
        candidates: list[dict[str, Any]],
        *,
        missing_msg: str,
        ambiguous_msg: str,
        check_signing_entity: bool,
    ) -> dict[str, Any]:
        if not candidates:
            return {
                "ok": False,
                "error_code": "MISSING_COMPANY",
                "error_message": missing_msg,
                "company_id": None,
                "company_name": "",
                "signing_entity_config_id": None,
                "source_contract_id": None,
                "candidate_company_ids": [],
            }
        company_ids = sorted(
            {int(r["company_id"]) for r in candidates if isinstance(r["company_id"], int)}
        )
        has_missing_company = any(not isinstance(r["company_id"], int) for r in candidates)
        if not company_ids:
            return {
                "ok": False,
                "error_code": "MISSING_COMPANY",
                "error_message": (
                    "命中的主合同缺少明确的甲方公司记录，请先在历史合同台账补齐签约主体"
                ),
                "company_id": None,
                "company_name": "",
                "signing_entity_config_id": None,
                "source_contract_id": candidates[-1]["contract_id"],
                "candidate_company_ids": [],
            }
        if has_missing_company:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_COMPANY",
                "error_message": (
                    f"{ambiguous_msg}（存在缺少甲方公司记录的同期有效主合同，无法排除主体冲突），"
                    "已暂停交人事核对"
                ),
                "company_id": None,
                "company_name": "",
                "signing_entity_config_id": None,
                "source_contract_id": None,
                "candidate_company_ids": company_ids,
            }
        if len(company_ids) > 1:
            names = dict(
                Organization.objects.filter(pk__in=company_ids).values_list(
                    "organization_id", "organization_name"
                )
            )
            name_str = "、".join(names.get(cid, f"#{cid}") for cid in company_ids)
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_COMPANY",
                "error_message": f"{ambiguous_msg}（冲突主体：{name_str}），已暂停交人事核对",
                "company_id": None,
                "company_name": "",
                "signing_entity_config_id": None,
                "source_contract_id": None,
                "candidate_company_ids": company_ids,
            }
        cid = company_ids[0]
        org, cfg, err = _company_meta(cid, require_signing_entity=check_signing_entity)
        chosen_row = max(
            [r for r in candidates if r["company_id"] == cid],
            key=lambda r: (r["starts_on"] or date.min, r["contract_id"]),
        )
        if err == "MISSING_COMPANY" or org is None:
            return {
                "ok": False,
                "error_code": "MISSING_COMPANY",
                "error_message": "主合同关联的签约主体公司不存在，请人工核对",
                "company_id": None,
                "company_name": "",
                "signing_entity_config_id": None,
                "source_contract_id": chosen_row["contract_id"],
                "candidate_company_ids": company_ids,
            }
        if err == "SIGNING_ENTITY_NOT_READY":
            return {
                "ok": False,
                "error_code": "SIGNING_ENTITY_NOT_READY",
                "error_message": (
                    f"签约主体「{org.organization_name}」未启用法大大电子签或未授权静默盖章"
                    "（严禁借用其他公司或母公司公章）"
                ),
                "company_id": org.pk,
                "company_name": org.organization_name,
                "signing_entity_config_id": cfg.pk if cfg else None,
                "source_contract_id": chosen_row["contract_id"],
                "candidate_company_ids": company_ids,
            }
        return {
            "ok": True,
            "error_code": "",
            "error_message": "",
            "company_id": org.pk,
            "company_name": org.organization_name,
            "signing_entity_config_id": cfg.pk if cfg else None,
            "source_contract_id": chosen_row["contract_id"],
            "candidate_company_ids": company_ids,
        }

    # 2) IN_SERVICE：按 as_of_date 查找当日有效的主合同
    if event == EVENT_IN_SERVICE:
        active = [
            r
            for r in main_rows
            if _period_covers_date(r["starts_on"], r["effective_end"], as_of_date)
        ]
        return _resolve_unique_from_rows(
            active,
            missing_msg=f"截至 {as_of_date.isoformat()} 未找到有效主合同，无法确定在职主体公司",
            ambiguous_msg=(
                f"截至 {as_of_date.isoformat()} 命中多份不同公司的有效主合同，无法唯一确定签约主体"
            ),
            check_signing_entity=require_signing_entity,
        )

    # 3) SAME_COMPANY_RENEWAL：核对原主合同甲方与本次续签确认甲方一致
    if event == EVENT_SAME_COMPANY_RENEWAL:
        if source_contract_id is not None:
            orig_rows = [r for r in main_rows if r["contract_id"] == source_contract_id]
        else:
            orig_rows = [
                r
                for r in main_rows
                if _period_covers_date(r["starts_on"], r["effective_end"], as_of_date)
            ]
            if not orig_rows:
                # 兼容即将到期或刚到期续签：查找截至 as_of_date 最近生效过的主合同
                started = [
                    r
                    for r in main_rows
                    if r["starts_on"] is not None and r["starts_on"] <= as_of_date
                ]
                if started:
                    max_start = max(r["starts_on"] for r in started)
                    orig_rows = [r for r in started if r["starts_on"] == max_start]
        base = _resolve_unique_from_rows(
            orig_rows,
            missing_msg="未找到可核对的原有效主合同，无法确认同公司续签甲方",
            ambiguous_msg="原主合同期间命中多份不同公司主合同，无法确认同公司续签甲方",
            check_signing_entity=require_signing_entity,
        )
        if not base["ok"]:
            return base
        if explicit_company_id is not None and explicit_company_id != base["company_id"]:
            return {
                **base,
                "ok": False,
                "error_code": "COMPANY_MISMATCH",
                "error_message": (
                    f"同公司续签主体不一致：原主合同甲方为「{base['company_name']}」，"
                    "与本次传入签约主体不同；如属跨公司换签请走「跨公司换签双文书」流程"
                ),
            }
        return base

    # 4) CROSS_COMPANY_RESIGN：返回双主体对（原主合同公司 A + 新公司 B），校验双方均配置静默签
    if event == EVENT_CROSS_COMPANY_RESIGN:
        if source_contract_id is not None:
            orig_rows = [r for r in main_rows if r["contract_id"] == source_contract_id]
        else:
            orig_rows = [
                r
                for r in main_rows
                if _period_covers_date(r["starts_on"], r["effective_end"], as_of_date)
            ]
        term_res = _resolve_unique_from_rows(
            orig_rows,
            missing_msg="未找到原有效主合同，无法确定解除协议甲方（原公司 A）",
            ambiguous_msg="原主合同期间命中多份不同公司主合同，无法确定解除协议甲方（原公司 A）",
            check_signing_entity=True,
        )
        if not term_res["ok"]:
            return {
                **term_res,
                "termination_company_id": term_res.get("company_id"),
                "termination_company_name": term_res.get("company_name", ""),
                "termination_entity_config_id": term_res.get("signing_entity_config_id"),
                "new_company_id": explicit_company_id,
                "new_company_name": "",
                "new_entity_config_id": None,
            }
        new_org, new_cfg, new_err = _company_meta(explicit_company_id, require_signing_entity=True)
        if new_err == "MISSING_COMPANY" or new_org is None:
            return {
                "ok": False,
                "error_code": "MISSING_COMPANY",
                "error_message": "跨公司换签必须明确指定新合同甲方公司（公司 B）",
                "company_id": None,
                "company_name": "",
                "signing_entity_config_id": None,
                "source_contract_id": term_res["source_contract_id"],
                "termination_company_id": term_res["company_id"],
                "termination_company_name": term_res["company_name"],
                "termination_entity_config_id": term_res["signing_entity_config_id"],
                "new_company_id": None,
                "new_company_name": "",
                "new_entity_config_id": None,
                "candidate_company_ids": [term_res["company_id"]],
            }
        if new_org.pk == term_res["company_id"]:
            return {
                "ok": False,
                "error_code": "SAME_COMPANY_NOT_CROSS_RESIGN",
                "error_message": "新合同甲方与原主合同甲方相同，请走常规同公司续签而非跨公司换签",
                "company_id": term_res["company_id"],
                "company_name": term_res["company_name"],
                "signing_entity_config_id": term_res["signing_entity_config_id"],
                "source_contract_id": term_res["source_contract_id"],
                "termination_company_id": term_res["company_id"],
                "termination_company_name": term_res["company_name"],
                "termination_entity_config_id": term_res["signing_entity_config_id"],
                "new_company_id": new_org.pk,
                "new_company_name": new_org.organization_name,
                "new_entity_config_id": new_cfg.pk if new_cfg else None,
                "candidate_company_ids": [term_res["company_id"]],
            }
        if new_err == "SIGNING_ENTITY_NOT_READY":
            return {
                "ok": False,
                "error_code": "SIGNING_ENTITY_NOT_READY",
                "error_message": (
                    f"新合同甲方「{new_org.organization_name}」未启用法大大电子签或未授权静默盖章"
                    "（严禁共用原公司公章）"
                ),
                "company_id": new_org.pk,
                "company_name": new_org.organization_name,
                "signing_entity_config_id": new_cfg.pk if new_cfg else None,
                "source_contract_id": term_res["source_contract_id"],
                "termination_company_id": term_res["company_id"],
                "termination_company_name": term_res["company_name"],
                "termination_entity_config_id": term_res["signing_entity_config_id"],
                "new_company_id": new_org.pk,
                "new_company_name": new_org.organization_name,
                "new_entity_config_id": new_cfg.pk if new_cfg else None,
                "candidate_company_ids": sorted({term_res["company_id"], new_org.pk}),
            }
        return {
            "ok": True,
            "error_code": "",
            "error_message": "",
            "company_id": new_org.pk,
            "company_name": new_org.organization_name,
            "signing_entity_config_id": new_cfg.pk if new_cfg else None,
            "source_contract_id": term_res["source_contract_id"],
            "termination_company_id": term_res["company_id"],
            "termination_company_name": term_res["company_name"],
            "termination_entity_config_id": term_res["signing_entity_config_id"],
            "new_company_id": new_org.pk,
            "new_company_name": new_org.organization_name,
            "new_entity_config_id": new_cfg.pk if new_cfg else None,
            "candidate_company_ids": sorted({term_res["company_id"], new_org.pk}),
        }

    # 5) RESIGNATION_CERT：追溯离职前最后有效的主合同（即使已终止亦可追溯）
    if event == EVENT_RESIGNATION_CERT:
        covering = [
            r
            for r in main_rows
            if _period_covers_date(r["starts_on"], r["effective_end"], as_of_date)
        ]
        if covering:
            return _resolve_unique_from_rows(
                covering,
                missing_msg="未找到离职前有效主合同，无法确定离职证明盖章主体",
                ambiguous_msg="离职日命中多份不同公司的有效主合同，无法确定离职证明盖章主体",
                check_signing_entity=require_signing_entity,
            )
        # 若原合同已终止或到期，按开始日 <= as_of_date 追溯最后有效的主合同
        historical = [
            r for r in main_rows if r["starts_on"] is not None and r["starts_on"] <= as_of_date
        ]
        if historical:
            # 以实际最晚有效日（effective_end 或 as_of_date）降序找出并列最后的合同
            def _end_rank(row: dict[str, Any]) -> tuple[date, date]:
                eff_end = row["effective_end"] or as_of_date
                return (min(eff_end, as_of_date), row["starts_on"] or date.min)

            best_end = max(_end_rank(r)[0] for r in historical)
            latest = [r for r in historical if _end_rank(r)[0] == best_end]
            return _resolve_unique_from_rows(
                latest,
                missing_msg="未找到离职前有效主合同，无法确定离职证明盖章主体",
                ambiguous_msg="离职前最后有效期间命中多份不同公司主合同，无法确定离职证明盖章主体",
                check_signing_entity=require_signing_entity,
            )
        return _resolve_unique_from_rows(
            [],
            missing_msg="未找到离职前有效主合同，无法确定离职证明盖章主体",
            ambiguous_msg="离职前命中多份不同公司主合同",
            check_signing_entity=require_signing_entity,
        )

    # 6) SCHOOL_DOC：追溯实习期间（或实习主合同）有效的甲方公司
    intern_rows = [r for r in main_rows if r["is_intern"]]
    if period_start is not None or period_end is not None:
        p_start = period_start or period_end
        p_end = period_end or period_start
        matched = [
            r
            for r in (intern_rows or main_rows)
            if _periods_overlap(r["starts_on"], r["effective_end"], p_start, p_end)
        ]
    else:
        matched = intern_rows
    return _resolve_unique_from_rows(
        matched,
        missing_msg="未找到对应实习期间的有效实习主合同，无法确定学校证明盖章主体",
        ambiguous_msg="对应实习期间命中多份不同公司的实习主合同，无法唯一确定学校证明盖章主体",
        check_signing_entity=require_signing_entity,
    )


def validate_template_fixed_company_consistency(
    template_version: ContractTemplateVersion | None,
    *,
    expected_company_id: int | None,
    expected_company_name: str,
    docx_bytes: bytes | None = None,
) -> tuple[bool, str]:
    """硬校验模板静态正文不得写死与本次解析甲方不符的其他已配置公司全称（TC-16）。"""

    if template_version is None or expected_company_id is None or not expected_company_name.strip():
        return True, ""

    raw = docx_bytes
    if raw is None:
        storage_key = (getattr(template_version, "source_file_path", "") or "").strip()
        if not storage_key:
            return (
                False,
                "SIGNATURE_COMPANY_CHECK_FAILED：合同模板缺少源文件存储路径，无法校验落款公司一致性",
            )
        try:
            with default_storage.open(storage_key, "rb") as stream:
                raw = stream.read()
        except Exception:
            return (
                False,
                "SIGNATURE_COMPANY_CHECK_FAILED：读取合同模板源文件失败，已阻断发单（Fail-Closed）",
            )

    try:
        plain_text = _extract_docx_all_text(raw)
    except Exception:
        return (
            False,
            "SIGNATURE_COMPANY_CHECK_FAILED：解析合同模板正文失败，无法校验固定公司落款一致性（Fail-Closed）",
        )

    static_text = _PLACEHOLDER_STRIP_RE.sub("", plain_text)
    if not static_text.strip():
        return True, ""

    expected_clean = expected_company_name.strip()
    other_company_names: set[str] = set()
    for cid, name in ContractSigningEntityConfig.objects.select_related("company").values_list(
        "company_id", "company__organization_name"
    ):
        if cid != expected_company_id and name and len(name.strip()) >= 4:
            other_company_names.add(name.strip())
    for cid, name in Organization.objects.filter(organization_type="COMPANY").values_list(
        "organization_id", "organization_name"
    ):
        if cid != expected_company_id and name and len(name.strip()) >= 4:
            other_company_names.add(name.strip())

    for other_name in sorted(other_company_names, key=len, reverse=True):
        if other_name == expected_clean or other_name in expected_clean:
            continue
        if other_name in static_text:
            return (
                False,
                f"SIGNATURE_COMPANY_MISMATCH：模板正文写死了其他公司名称「{other_name}」，"
                f"与本次解析合同甲方「{expected_clean}」不一致，已阻断发单（严禁错盖公章或回退）",
            )
    return True, ""
