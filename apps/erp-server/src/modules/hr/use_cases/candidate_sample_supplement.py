"""保存本地候选人样本的补采确认，并记录操作人。"""

from django.db import connection, transaction
from ninja.errors import HttpError

from modules.audit.services import record_business_operation

from ..models import Candidate
from .onboarding_access import authorize_onboarding_action as _authorize
from .onboarding_access import require_onboarding_simulation

SOURCE_PREFIX = "local-candidate-sample:"
ELIGIBLE_IDS = frozenset(f"sample-{index + 1}" for index in range(36) if index % 4 in (0, 1))
MISSING_NUMBER_IDS = frozenset(f"sample-{index + 1}" for index in range(0, 36, 11))


def lock_local_candidate_updates():
    """串行处理本地样本写入、编号核验和培训转入职。"""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [78293, 1])


def candidate_sample_confirmations(actor):
    require_onboarding_simulation()
    _authorize(actor, "hr.view_candidate")
    keys = Candidate.objects.filter(source_key__startswith=SOURCE_PREFIX).values_list(
        "source_key", flat=True
    )
    return {"confirmed_ids": sorted(key.removeprefix(SOURCE_PREFIX) for key in keys)}


@transaction.atomic
def confirm_candidate_samples(actor, source_ids, *, recruitment_number=None):
    require_onboarding_simulation()
    _authorize(actor, "hr.view_candidate")
    _authorize(actor, "hr.add_candidate")
    lock_local_candidate_updates()
    if recruitment_number is not None:
        from .candidate_training import verify_local_recruitment_number

        if len(source_ids) != 1 or source_ids[0] not in MISSING_NUMBER_IDS:
            raise HttpError(400, "请选择一条缺少招聘编号的来源记录")
        source_id = source_ids[0]
        save_sample_candidate(
            actor,
            source_id,
            source_prefix=SOURCE_PREFIX,
            details={
                "source_record_id": source_id,
                "source": "local_sample",
                "recruitment_number": None,
            },
        )
        candidate = Candidate.objects.get(source_key=SOURCE_PREFIX + source_id)
        verify_local_recruitment_number(actor, candidate.pk, recruitment_number=recruitment_number)
        return candidate_sample_confirmations(actor)
    if not set(source_ids) <= ELIGIBLE_IDS:
        raise HttpError(400, "所选来源记录中含有不可补采的样本")

    # 固定写入顺序并使用数据库唯一键，重复提交复用原记录。
    for source_id in sorted(set(source_ids)):
        candidate_index = int(source_id.removeprefix("sample-")) - 1
        number = (
            None
            if candidate_index % 11 == 0
            else f"DEMO-{1 if candidate_index == 12 else candidate_index:03d}"
        )
        existing = (
            Candidate.objects.select_for_update()
            .filter(source_key=SOURCE_PREFIX + source_id)
            .first()
        )
        if existing is not None and number and not existing.details.get("recruitment_number"):
            existing.details = {**existing.details, "recruitment_number": number}
            existing.save(update_fields=["details", "updated_at"])
        save_sample_candidate(
            actor,
            source_id,
            source_prefix=SOURCE_PREFIX,
            details={
                "source_record_id": source_id,
                "source": "local_sample",
                "recruitment_number": number,
            },
        )
    return candidate_sample_confirmations(actor)


def save_sample_candidate(actor, source_id, *, source_prefix, details=None):
    """按来源标识写入样本，并在首次写入时审计。"""
    candidate, created = Candidate.objects.get_or_create(
        source_key=f"{source_prefix}{source_id}",
        defaults={"details": details or {"source_record_id": source_id, "source": "local_sample"}},
    )
    if created:
        record_business_operation(
            actor=actor,
            action="candidate.sample_supplemented",
            object_type="candidate",
            object_id=candidate.pk,
            after={"source_record_id": source_id},
        )
    from .onboarding_material_matching import reconcile_onboarding_material

    reconcile_onboarding_material(candidate.details.get("recruitment_number"))
    return created
