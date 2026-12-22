"""离职生效后结束对应主合同执行；联动与人工登记分别留痕。

依据 2.10.0 §3.1「离职联动」与 §4.7「提前终止登记与离职联动」：
- 只终止劳动、劳务或实习主合同，保密等其他协议独立判断；
- 终止生效日沿用离职生效日（最后工作日次日北京时间 00:00）；
- 识别主合同依据合同类型与人员办理关联，依据不足时保留核对原因；
- 同一业务事实只应用一次，重复调用保持幂等。
"""

import logging
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from modules.audit.services import record_business_operation

from ..models import EmploymentContract, Person, Resignation
from .employment_types import resolve_contract_type

logger = logging.getLogger(__name__)

BJ = ZoneInfo("Asia/Shanghai")

EXIT_SOURCE_RESIGNATION = "resignation_link"
EXIT_SOURCE_LATE_SIGNATURE = "resignation_link_late_signature"

MAIN_KINDS = ("劳动", "劳务", "实习")
# 保密、竞业、知识产权、解除/终止、专项确认、补充协议等均非主合同。
AUXILIARY_KINDS = (
    "保密",
    "NDA",
    "竞业",
    "知识产权",
    "专利",
    "著作权",
    "培训服务期",
    "培训协议",
)
NON_MAIN_KINDS = (
    "解除",
    "终止",
    "确认",
    "补充",
    *AUXILIARY_KINDS,
)

SIGNED_STATES = {"signed", "archived"}


def contract_type_for_person(person) -> str:
    """用工类型到合同类型的显示映射；未知及笼统实习生保持空值，不盲目发单。"""
    return resolve_contract_type(getattr(person, "employment_type", ""))


def is_main_contract(details: dict) -> bool | None:
    """主合同判定；None 表示依据不足，须保留核对原因而不能默认终止。"""
    if not isinstance(details, dict):
        return None
    category = str(details.get("contract_category") or "").strip().upper()
    if category == "MAIN":
        return True
    if category in {
        "AUXILIARY",
        "TERMINATION",
        "SPECIAL_CONFIRMATION",
        "RESIGNATION_CONFIRMATION",
    }:
        return False
    text = str(details.get("contract_type") or "").strip()
    text_upper = text.upper()
    if any(word.upper() in text_upper for word in NON_MAIN_KINDS):
        return False
    if any(word in text for word in MAIN_KINDS):
        return True
    # 入职办理直签的合同只有一份，办理关联本身就是主合同依据。
    if details.get("source") == "fadada_direct":
        return True
    return None


def _signed(contract) -> bool:
    details = contract.details if isinstance(contract.details, dict) else {}
    if details.get("terminal_result_conflict") is True:
        return False
    # 法大大直签写 state，历史手工台账可能只写 signing_status，两种口径都要认。
    return (
        details.get("state") in SIGNED_STATES
        or details.get("signing_status") == "signed"
        or bool(details.get("signed_at"))
    )


def _write_link_failure(contract, *, change_id, error, effective_on):
    details = contract.details if isinstance(contract.details, dict) else {}
    link = {
        "state": "failed",
        "change_id": change_id,
        "effective_on": effective_on.isoformat() if effective_on else None,
        "error": error,
        "attempted_at": timezone.now().isoformat(),
    }
    contract.details = {**details, "exit_link": link}
    contract.save(update_fields=["details", "updated_at"])
    record_business_operation(
        actor=None,
        action="employment_contract.exit_link_failed",
        object_type="employment_contract",
        object_id=contract.pk,
        after={"change_id": change_id, "error": error, "effective_on": link["effective_on"]},
        reason="离职合同终止联动失败，保留原执行依据待续办",
    )


def _apply_one(contract, *, effective_on, source, change_id, reason, ledger_terms=None) -> str:
    details = contract.details if isinstance(contract.details, dict) else {}
    link = details.get("exit_link") if isinstance(details.get("exit_link"), dict) else {}
    target = effective_on.isoformat()
    # 再次离职不能覆盖前一段任职已经生效的离职凭据。
    if (
        link.get("state") == "applied"
        and link.get("effective_on")
        and link["effective_on"] <= target
    ):
        return "already_applied"
    if not _signed(contract):
        # 未取得签署事实的合同不构成正在执行的合同，交由退出异常待办处理。
        return "unsigned"
    terms = details.get("terms") if isinstance(details.get("terms"), dict) else {}
    previous_termination = terms.get("termination_effective_on")
    keep_registration = (
        previous_termination and date.fromisoformat(previous_termination) <= effective_on
    )
    # 台账更正的日期用于判断是否覆盖离职日，不能覆盖供应商的原始签署期限。
    period = ledger_terms if ledger_terms is not None else terms
    starts_on = period.get("starts_on")
    ends_on = period.get("ends_on")
    replacement = period.get("replacement_effective_on")
    if isinstance(starts_on, str) and starts_on > target:
        # 合同尚未进入执行期间，终止日早于起始日不构成有效终止。
        return "not_started"
    if isinstance(replacement, str) and replacement <= target:
        # 续签替代已先结束该合同，保留替代边界，不再叠加终止事实。
        return "already_superseded"
    if isinstance(ends_on, str) and ends_on < target:
        # 离职日已在合同到期之后，保留自然到期事实，不改成终止。
        return "already_expired"
    new_terms = (
        terms
        if keep_registration
        else {
            **terms,
            "termination_effective_on": target,
            "termination_source": source,
            "revision": terms.get("revision", 0) + 1,
        }
    )
    exit_link = {
        "state": "applied",
        "change_id": change_id,
        "source": source,
        "effective_on": target,
        "applied_at": timezone.now().isoformat(),
    }
    if previous_termination:
        # 执行、续签识别和薪资都读取 terms 中的实际终止日，原登记单独留痕。
        exit_link["previous_termination"] = {
            key: value for key, value in terms.items() if key.startswith("termination_")
        }
    contract.details = {
        **details,
        "terms": new_terms,
        "exit_link": exit_link,
        "historical_revision": details.get("historical_revision", 0) + 1,
    }
    contract.save(update_fields=["details", "updated_at"])
    record_business_operation(
        actor=None,
        action="employment_contract.exit_link_recorded"
        if keep_registration
        else "employment_contract.terminated_by_exit",
        object_type="employment_contract",
        object_id=contract.pk,
        before={"termination_effective_on": previous_termination},
        after={
            "change_id": change_id,
            "effective_on": target,
            "termination_effective_on": new_terms["termination_effective_on"],
            "termination_source": new_terms.get("termination_source"),
        },
        reason=reason,
    )
    return "already_terminated" if keep_registration else "applied"


def _person_contracts(person_id):
    # 台账历史数据可能把 person_id 存成数字、字符串或驼峰 personId，先都取回再按对象核对。
    return list(
        EmploymentContract.objects.select_for_update()
        .filter(status="ACTIVE")
        .filter(
            Q(details__person_id=person_id)
            | Q(details__person_id=str(person_id))
            | Q(details__personId=person_id)
        )
        .order_by("pk")
    )


def terminate_main_contracts_for_exit(
    person, *, effective_on: date, change_id, reason: str
) -> dict[str, int]:
    """离职正式生效时结束该人员全部主合同执行。

    单份合同失败只记录该合同的执行结果与原因，不抛异常：离职撤销访问与
    合同台账续办是两件事，不能让合同登记失败回退已经生效的离职。
    """
    person_id = getattr(person, "pk", person)
    if not isinstance(effective_on, date):
        raise ValueError("effective_on must be a date")
    result = {
        "applied": 0,
        "already_applied": 0,
        "already_terminated": 0,
        "already_expired": 0,
        "already_superseded": 0,
        "not_started": 0,
        "unsigned": 0,
        "unknown": 0,
        "failed": 0,
    }
    from .historical_contracts import _ledger_facts

    for contract in _person_contracts(person_id):
        details = contract.details if isinstance(contract.details, dict) else {}
        if details.get("ledger_deleted") is True:
            continue
        # JSON 过滤可能命中字符串或驼峰键，按对象值再核对一次，避免误改他人合同。
        stored_person = details.get("person_id", details.get("personId"))
        if stored_person != person_id and str(stored_person) != str(person_id):
            continue
        projected = _ledger_facts(contract)
        main = is_main_contract(projected)
        if main is None:
            result["unknown"] += 1
            continue
        if main is False:
            continue
        try:
            with transaction.atomic():
                outcome = _apply_one(
                    contract,
                    effective_on=effective_on,
                    source=EXIT_SOURCE_RESIGNATION,
                    change_id=change_id,
                    reason=reason,
                    ledger_terms=projected.get("terms")
                    if isinstance(projected.get("terms"), dict)
                    else None,
                )
        except Exception as error:  # noqa: BLE001 - 单份合同失败不得影响其他合同与离职
            logger.exception(
                "contract exit link failed contract_id=%s change_id=%s", contract.pk, change_id
            )
            result["failed"] += 1
            try:
                with transaction.atomic():
                    _write_link_failure(
                        contract,
                        change_id=change_id,
                        error=type(error).__name__,
                        effective_on=effective_on,
                    )
            except Exception:  # noqa: BLE001 - 留痕失败只记日志
                logger.exception(
                    "contract exit link failure not recorded contract_id=%s", contract.pk
                )
            continue
        result[outcome] = result.get(outcome, 0) + 1
    return result


def apply_historical_contract_exit(contract, facts) -> bool:
    """在台账写入事务内复核已签主合同，返回是否已连同离职依据保存本次改动。"""
    if not facts.get("signed_at") or is_main_contract(facts) is not True:
        return False
    terms = facts["terms"]
    if not terms.get("starts_on"):
        return False
    # 起始日之后首次离职结束该段任职。复聘当日开始的新合同不沿用前一段离职。
    resignation = (
        Resignation.objects.filter(
            person_id=facts["person_id"],
            status="APPLIED",
            last_working_date__gte=terms["starts_on"],
        )
        .order_by("last_working_date", "pk")
        .first()
    )
    if resignation is None:
        return False
    outcome = _apply_one(
        contract,
        effective_on=resignation.last_working_date + timedelta(days=1),
        source=EXIT_SOURCE_LATE_SIGNATURE,
        change_id=resignation.change_id,
        reason="补录或更正已签主合同，按对应任职的离职生效日核对执行期限",
        ledger_terms=terms,
    )
    return outcome in {"applied", "already_terminated"}


def _parse_contract_anchor_date(details: dict) -> date | None:
    """提取合同生效/签署基准日，用于按任期匹配对应的历史离职事实（兼容复聘）。"""
    from contextlib import suppress

    from django.utils.dateparse import parse_datetime

    candidates: list[date] = []
    terms = details.get("terms")
    if isinstance(terms, dict):
        raw_start = terms.get("starts_on")
        if isinstance(raw_start, str) and raw_start:
            with suppress(ValueError):
                candidates.append(date.fromisoformat(raw_start))
    raw_signed = details.get("signed_at")
    if isinstance(raw_signed, str) and raw_signed:
        parsed_dt = parse_datetime(raw_signed)
        if parsed_dt is not None:
            if timezone.is_aware(parsed_dt):
                candidates.append(timezone.localtime(parsed_dt, BJ).date())
            else:
                candidates.append(parsed_dt.date())
        else:
            with suppress(ValueError):
                candidates.append(date.fromisoformat(raw_signed[:10]))
    return min(candidates) if candidates else None


def apply_late_signature_exit(contract, *, person_id, reason: str) -> str | None:
    """签署或合同记录迟到时，按合同对应任职区间重新应用已生效的离职事实（兼容同档复聘）。"""
    person = Person.objects.filter(pk=person_id).only("employment_status").first()
    if person is None:
        return None
    from .historical_contracts import _ledger_facts

    raw_details = contract.details if isinstance(contract.details, dict) else {}
    if raw_details.get("ledger_deleted") is True:
        return None
    projected = _ledger_facts(contract) if isinstance(contract.details, dict) else {}
    anchor_date = _parse_contract_anchor_date(projected)
    if anchor_date is not None:
        resignation = (
            Resignation.objects.filter(
                person_id=person_id,
                status="APPLIED",
                last_working_date__gte=anchor_date,
            )
            .order_by("last_working_date", "pk")
            .first()
        )
    elif person.employment_status == Person.EmploymentStatus.LEFT:
        resignation = (
            Resignation.objects.filter(person_id=person_id, status="APPLIED")
            .order_by("-last_working_date", "-pk")
            .first()
        )
    else:
        resignation = None
    if resignation is None or resignation.last_working_date is None:
        return None
    effective_on = resignation.last_working_date + timedelta(days=1)
    change_id = resignation.change_id
    try:
        with transaction.atomic():
            return _apply_one(
                contract,
                effective_on=effective_on,
                source=EXIT_SOURCE_LATE_SIGNATURE,
                change_id=change_id,
                reason=reason,
                ledger_terms=projected.get("terms")
                if isinstance(projected.get("terms"), dict)
                else None,
            )
    except Exception as error:  # noqa: BLE001 - 归档与终止分别判断
        logger.exception(
            "late signature exit link failed contract_id=%s change_id=%s", contract.pk, change_id
        )
        try:
            with transaction.atomic():
                _write_link_failure(
                    contract,
                    change_id=change_id,
                    error=type(error).__name__,
                    effective_on=effective_on,
                )
        except Exception:  # noqa: BLE001
            logger.exception("late signature exit failure not recorded contract_id=%s", contract.pk)
        return "failed"


def exited_person_effective_on(person_id) -> date | None:
    """已生效离职的合同终止日；未离职或无有效离职事实时返回 None。"""
    person = Person.objects.filter(pk=person_id).only("employment_status").first()
    if person is None or person.employment_status != Person.EmploymentStatus.LEFT:
        return None
    resignation = (
        Resignation.objects.filter(person_id=person_id, status="APPLIED")
        .order_by("-last_working_date", "-pk")
        .first()
    )
    if resignation is None or resignation.last_working_date is None:
        return None
    return resignation.last_working_date + timedelta(days=1)
