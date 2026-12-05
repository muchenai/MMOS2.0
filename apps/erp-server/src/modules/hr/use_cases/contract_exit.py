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

logger = logging.getLogger(__name__)

BJ = ZoneInfo("Asia/Shanghai")

EXIT_SOURCE_RESIGNATION = "resignation_link"
EXIT_SOURCE_LATE_SIGNATURE = "resignation_link_late_signature"

MAIN_KINDS = ("劳动", "劳务", "实习")
# 保密、竞业、知识产权等约定独立于劳动关系，按各自期限与终止事实继续判断。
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

SIGNED_STATES = {"signed", "archived"}


def contract_type_for_person(person) -> str:
    """用工类型到合同类型的显示映射；未知保持空值，不按姓名或岗位推断。"""
    employment_type = (getattr(person, "employment_type", "") or "").strip().upper()
    if employment_type in {"FULL_TIME", "FULLTIME", "全职"}:
        return "劳动合同"
    if employment_type in {"INTERN", "INTERNSHIP", "实习", "实习生"}:
        return "实习协议"
    if employment_type in {
        "CONTRACTOR",
        "PART_TIME",
        "REEMPLOYED",
        "劳务",
        "兼职",
        "返聘",
    }:
        return "劳务协议"
    return ""


def is_main_contract(details: dict) -> bool | None:
    """主合同判定；None 表示依据不足，须保留核对原因而不能默认终止。"""
    if not isinstance(details, dict):
        return None
    category = details.get("contract_category")
    if category in {"MAIN", "AUXILIARY"}:
        return category == "MAIN"
    text = str(details.get("contract_type") or "")
    if any(word in text for word in AUXILIARY_KINDS):
        return False
    if any(word in text for word in MAIN_KINDS):
        return True
    # 入职办理直签的合同只有一份，办理关联本身就是主合同依据。
    if details.get("source") == "fadada_direct":
        return True
    return None


def _signed(contract) -> bool:
    details = contract.details if isinstance(contract.details, dict) else {}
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


def _apply_one(contract, *, effective_on, source, change_id, reason) -> str:
    details = contract.details if isinstance(contract.details, dict) else {}
    link = details.get("exit_link") if isinstance(details.get("exit_link"), dict) else {}
    if link.get("change_id") == change_id and link.get("state") == "applied":
        return "already_applied"
    if not _signed(contract):
        # 未取得签署事实的合同不构成正在执行的合同，交由退出异常待办处理。
        return "unsigned"
    terms = details.get("terms") if isinstance(details.get("terms"), dict) else {}
    if terms.get("termination_effective_on"):
        # 已有更早的终止或续签替代边界时保留原事实，不重复覆盖。
        return "already_terminated"
    target = effective_on.isoformat()
    starts_on = terms.get("starts_on")
    ends_on = terms.get("ends_on")
    replacement = terms.get("replacement_effective_on")
    if isinstance(starts_on, str) and starts_on > target:
        # 合同尚未进入执行期间，终止日早于起始日不构成有效终止。
        return "not_started"
    if isinstance(replacement, str) and replacement <= target:
        # 续签替代已先结束该合同，保留替代边界，不再叠加终止事实。
        return "already_superseded"
    if isinstance(ends_on, str) and ends_on < target:
        # 离职日已在合同到期之后，保留自然到期事实，不改成终止。
        return "already_expired"
    new_terms = {
        **terms,
        "termination_effective_on": effective_on.isoformat(),
        "termination_source": source,
        "revision": terms.get("revision", 0) + 1,
    }
    contract.details = {
        **details,
        "terms": new_terms,
        "exit_link": {
            "state": "applied",
            "change_id": change_id,
            "source": source,
            "effective_on": effective_on.isoformat(),
            "applied_at": timezone.now().isoformat(),
        },
    }
    contract.save(update_fields=["details", "updated_at"])
    record_business_operation(
        actor=None,
        action="employment_contract.terminated_by_exit",
        object_type="employment_contract",
        object_id=contract.pk,
        before=terms,
        after=new_terms,
        reason=reason,
    )
    return "applied"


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
    for contract in _person_contracts(person_id):
        details = contract.details if isinstance(contract.details, dict) else {}
        # JSON 过滤可能命中字符串或驼峰键，按对象值再核对一次，避免误改他人合同。
        stored_person = details.get("person_id", details.get("personId"))
        if stored_person != person_id and str(stored_person) != str(person_id):
            continue
        main = is_main_contract(details)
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


def apply_late_signature_exit(contract, *, person_id, reason: str) -> str | None:
    """签署或合同记录迟到时，重新应用该人员已生效的离职事实。"""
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
