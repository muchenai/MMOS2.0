"""记录本地候选人培训评定，并按结果衔接入职办理。"""

from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation

from ..models import Candidate, PendingOnboarding
from .candidate_copy_supplement import COPY_SOURCE_PREFIX
from .candidate_intake import candidate_batch_date
from .candidate_sample_supplement import (
    ELIGIBLE_IDS,
    SOURCE_PREFIX,
    _authorize,
    lock_local_candidate_updates,
)


@transaction.atomic
def record_local_training_pass(
    actor, candidate_id, *, day, outcome="passed", subsidy_days=None, reserve_requirement=None
):
    """按顺序记录两天培训结果，第二天通过时创建或复用清单。"""
    _authorize(actor, "hr.change_candidate")
    if day not in (1, 2):
        raise HttpError(400, "培训日须为第一天或第二天")
    if outcome not in {"passed", "eliminated", "reserve"} or (day == 1 and outcome == "reserve"):
        raise HttpError(400, "培训结果不适用于当前培训日")
    if outcome == "eliminated":
        try:
            days = Decimal(str(subsidy_days))
        except InvalidOperation as exc:
            raise HttpError(400, "请填写实际补贴天数") from exc
        if not days.is_finite() or not 0 <= days <= 2 or days.as_tuple().exponent < -1:
            raise HttpError(400, "实际补贴天数须为0至2天，最多一位小数")
    if outcome == "reserve" and not (reserve_requirement or "").strip():
        raise HttpError(400, "请填写培训储备的分流要求")
    if day == 2 and outcome == "passed":
        _authorize(actor, "hr.add_pendingonboarding")
    lock_local_candidate_updates()
    candidate = _local_candidates().select_for_update().filter(pk=candidate_id).first()
    if candidate is None:
        raise HttpError(404, "未找到已补采的本地候选人")
    if (
        candidate.source_key.startswith(SOURCE_PREFIX)
        and candidate.source_key.removeprefix(SOURCE_PREFIX) not in ELIGIBLE_IDS
    ):
        raise HttpError(409, "候选人须完成岗位核对或分流后才能参加内部培训评定")

    # 本地评定单独保存，来源表的首日状态保留供核对。
    details = candidate.details
    training = details.get("local_training", {})
    first = training.get("day_1", {})
    if day == 2 and (not first or first.get("outcome", "passed") != "passed"):
        raise HttpError(409, "须先记录第一天培训通过")
    day_key = f"day_{day}"
    if day_key in training:
        previous = training[day_key]
        if (
            previous.get("outcome", "passed") == outcome
            and (outcome != "eliminated" or Decimal(previous["subsidy_days"]) == days)
            and (
                outcome != "reserve"
                or previous["reserve_requirement"] == reserve_requirement.strip()
            )
        ):
            return previous
        raise HttpError(409, "本日已有评定结果，须走人事更正流程")

    now = timezone.now()
    result = {
        "passed_at": now.isoformat(),
        "passed_date": candidate_batch_date(now).isoformat(),
        "onboarding_id": None,
    }
    if outcome != "passed":
        result = {"outcome": outcome, "assessed_at": now.isoformat(), "onboarding_id": None}
        if outcome == "eliminated":
            result.update(subsidy_days=str(days), subsidy_amount=int(days * 80))
        else:
            result["reserve_requirement"] = reserve_requirement.strip()
    if day == 2 and outcome == "passed":
        # 编号核验尚未完成时先交人事核对，避免把不同候选人关联到同一清单。
        number = details.get("recruitment_number")
        if not number or details.get("recruitment_link") != "ready":
            raise HttpError(409, "招聘编号须先完成核验")
        if (
            _local_candidates()
            .filter(details__recruitment_number=number)
            .exclude(pk=candidate.pk)
            .exists()
        ):
            raise HttpError(409, "招聘编号重复，须由人事核对")
        onboarding, _ = PendingOnboarding.objects.get_or_create(
            details__local_training_candidate_id=candidate.pk,
            defaults={
                "details": {
                    "local_training_candidate_id": candidate.pk,
                    "recruitment_number": number,
                    "training_passed_date": result["passed_date"],
                    "local_account": {"status": "pending"},
                },
            },
        )
        result["onboarding_id"] = onboarding.pk

    candidate.details = {**details, "local_training": {**training, day_key: result}}
    candidate.save(update_fields=["details", "updated_at"])
    record_business_operation(
        actor=actor,
        action="candidate.training_passed"
        if outcome == "passed"
        else "candidate.training_assessed",
        object_type="candidate",
        object_id=candidate.pk,
        after={
            "training_day": day,
            "training_outcome": outcome,
            "onboarding_id": result["onboarding_id"],
        },
    )
    return result


def _local_candidates():
    return Candidate.objects.filter(
        Q(source_key__startswith=COPY_SOURCE_PREFIX) | Q(source_key__startswith=SOURCE_PREFIX)
    )


def local_training_candidates(actor):
    _authorize(actor, "hr.view_candidate")
    can_edit = actor.has_perm("hr.change_candidate")
    can_create = actor.has_perm("hr.add_pendingonboarding")
    candidates = _local_candidates().order_by("-pk")
    rows = []
    for candidate in candidates:
        can_assess = can_edit and (
            not candidate.source_key.startswith(SOURCE_PREFIX)
            or candidate.source_key.removeprefix(SOURCE_PREFIX) in ELIGIBLE_IDS
        )
        details = candidate.details
        training = details.get("local_training", {})
        first = training.get("day_1", {})
        second = training.get("day_2", {})
        latest = second or first
        rows.append(
            {
                "id": candidate.pk,
                "source_record_id": candidate.source_key.removeprefix(COPY_SOURCE_PREFIX),
                "recruitment_number": details.get("recruitment_number"),
                "number_verified": details.get("recruitment_link") == "ready",
                "day_one_passed": bool(first) and first.get("outcome", "passed") == "passed",
                "day_one_outcome": first.get("outcome", "passed") if first else None,
                "day_two_outcome": second.get("outcome", "passed") if second else None,
                "subsidy_days": latest.get("subsidy_days"),
                "subsidy_amount": latest.get("subsidy_amount"),
                "reserve_requirement": latest.get("reserve_requirement"),
                "onboarding_id": second.get("onboarding_id"),
                "can_edit": can_assess,
                "can_create_onboarding": can_assess and can_create,
            }
        )
    return rows


@transaction.atomic
def verify_local_recruitment_number(actor, candidate_id, *, recruitment_number=None):
    """确认本地样本编号存在且在本地候选库唯一。"""
    _authorize(actor, "hr.change_candidate")
    lock_local_candidate_updates()
    candidate = _local_candidates().select_for_update().filter(pk=candidate_id).first()
    if candidate is None:
        raise HttpError(404, "未找到已补采的本地候选人")
    number = candidate.details.get("recruitment_number")
    if recruitment_number is not None:
        supplied = recruitment_number.strip()
        if not supplied or len(supplied) > 128:
            raise HttpError(422, "请输入有效的招聘编号")
        if number and number != supplied:
            raise HttpError(409, "已有招聘编号，请刷新后核对")
        if candidate.details.get("local_training", {}).get("day_2", {}).get("onboarding_id"):
            raise HttpError(409, "已生成入职清单，请核对原办理")
        number = supplied
    if not number:
        raise HttpError(409, "候选人缺少招聘编号")
    if (
        _local_candidates()
        .filter(details__recruitment_number=number)
        .exclude(pk=candidate.pk)
        .exists()
    ):
        raise HttpError(409, "招聘编号重复，须先核对来源")
    if (
        candidate.details.get("recruitment_link") != "ready"
        or candidate.details.get("recruitment_number") != number
    ):
        candidate.details = {
            **candidate.details,
            "recruitment_number": number,
            "recruitment_link": "ready",
        }
        candidate.save(update_fields=["details", "updated_at"])
        record_business_operation(
            actor=actor,
            action="candidate.local_number_verified",
            object_type="candidate",
            object_id=candidate.pk,
        )
