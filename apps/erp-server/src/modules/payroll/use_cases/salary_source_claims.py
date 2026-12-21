"""试算只核对既有占用，终审锁账事务才登记来源明细的归属。"""

from datetime import date, timedelta
from itertools import batched

from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from ..models import (
    PayrollCloseRow,
    PayrollCloseVersion,
    PayrollSensitiveAuditLog,
    PayrollSourceClaim,
)
from .salary_source_details import (
    DETAIL_FIELD,
    claim_modes,
    conflicting_claims,
    legacy_may_overlap,
    may_reuse,
)


def _promoted_snapshot_close_ids(snapshot_closes: list[tuple[int, int, str]]) -> set[int]:
    """返回已通过飞书终审关联归档（ARCHIVED）的试算快照版本主键集合。"""
    if not snapshot_closes:
        return set()
    by_draft: dict[int, set[tuple[int, str]]] = {}
    for close_id, draft_id, digest in snapshot_closes:
        by_draft.setdefault(draft_id, set()).add((close_id, digest))
    promoted: set[int] = set()
    links = PayrollSensitiveAuditLog.objects.filter(
        action="salary_close.approval_link",
        detail_json__draft_id__in=list(by_draft),
        detail_json__terminal__isnull=False,
    ).values_list(
        "detail_json__draft_id",
        "detail_json__reference",
        "detail_json__terminal__digest",
    )
    for draft_id, close_id, digest in links:
        if (close_id, digest) in by_draft.get(draft_id, ()):
            promoted.add(close_id)
    return promoted


def _stale_unpromoted_snapshot_claim_pks(group: str, keys) -> list[int]:
    """找出历史上由未终审 CALCULATED_SNAPSHOT 残留且已过期的来源认领行主键。"""
    newer_close = PayrollCloseVersion.objects.filter(
        month=OuterRef("first_row__close__month"),
        version__gt=OuterRef("first_row__close__version"),
    )
    stale_q = Q(first_row__close__approval_evidence__contains={"mode": "CALCULATED_SNAPSHOT"}) & (
        Exists(newer_close)
        | ~Q(first_row__close__draft__state="CALCULATED")
        | ~Q(first_row__close__draft__revision=F("first_row__close__calculation__revision"))
    )
    candidates: list[tuple[int, int, int, str]] = []
    for page in batched(keys, 4000, strict=False):
        candidates.extend(
            PayrollSourceClaim.objects.filter(group=group, detail_key__in=page)
            .filter(stale_q)
            .values_list(
                "pk",
                "first_row__close_id",
                "first_row__close__draft_id",
                "first_row__close__digest",
            )
        )
    if not candidates:
        return []
    promoted = _promoted_snapshot_close_ids([(cid, did, dig) for _, cid, did, dig in candidates])
    return [pk for pk, cid, _, _ in candidates if cid not in promoted]


def _owners(group, keys):
    owners = {}
    stale_pks = set(_stale_unpromoted_snapshot_claim_pks(group, keys))
    for page in batched(keys, 4000, strict=False):
        qs = PayrollSourceClaim.objects.filter(group=group, detail_key__in=page)
        if stale_pks:
            qs = qs.exclude(pk__in=stale_pks)
        owners.update(
            (key, (pid, salary, source, recurring))
            for key, pid, salary, source, recurring in qs.values_list(
                "detail_key",
                "first_row__person_id",
                "first_row__close__month",
                "source_month",
                "recurring",
            )
        )
    return owners


@sensitive_variables()
def source_conflicts(group, month, source_month, rows, *, competing_keys=()):
    keys = {
        key: (pid, recurring)
        for pid, row in rows.items()
        for key, recurring in claim_modes(group, row[DETAIL_FIELD[group]]).items()
    }
    blocked = conflicting_claims(keys, _owners(group, keys), month, source_month, competing_keys)
    people = {pid for pid, recurring in keys.values() if not recurring}
    if not people:
        return blocked
    legacy = (
        PayrollCloseRow.objects.filter(person_id__in=people)
        .exclude(close__month=month)
        .exclude(snapshot__contains={"source_details": {"version": 1, DETAIL_FIELD[group]: []}})
    )
    if group == "insurance":
        prior = (source_month - timedelta(days=1)).replace(day=1)
        legacy = legacy.filter(close__month__in=(prior, source_month))
    for pid, locked_month, snapshot in legacy.values_list(
        "person_id", "close__month", "snapshot"
    ).iterator():
        if legacy_may_overlap(group, snapshot, locked_month, source_month):
            blocked[pid] = "旧锁账缺少可排除重复认领的原始明细，须先核对历史依据"
    return blocked


@sensitive_variables()
def freeze_source_details(month, ids):
    from .monthly_source_releases import read_publication

    frozen = {pid: {"version": 1} for pid in ids}
    for group, field in DETAIL_FIELD.items():
        source = read_publication(group, month=month, person_ids=ids)
        if source["state"] != "CONFIRMED" or source.get("blocked_people"):
            raise HttpError(409, "专项审批或五险实缴来源未核准、重复认领或历史依据不完整")
        if source["rows"].keys() != frozen.keys():
            raise HttpError(409, "工资月人员的专项或五险来源仍有缺项，不能锁账")
        for pid, row in source["rows"].items():
            frozen[pid][field] = row[field]
            frozen[pid][f"{group}_digest"] = source["source_digest"]
    return frozen


@transaction.atomic
@sensitive_variables()
def reserve_source_details(close, rows):
    """并发锁账由明细唯一约束裁决，再核对实际首占方。更正复用原认领。"""
    for group, field in DETAIL_FIELD.items():
        wanted = {}
        for row in rows:
            details = row.snapshot["source_details"][field]
            source = (
                date.fromisoformat(row.snapshot["fee_months"]["social"] + "-01")
                if group == "insurance"
                else close.month
            )
            for key, recurring in claim_modes(group, details).items():
                if key in wanted:
                    raise HttpError(409, "同一来源明细不能在工资表中出现两次")
                wanted[key] = (row, source, recurring)
        stale_pks = _stale_unpromoted_snapshot_claim_pks(group, wanted)
        if stale_pks:
            PayrollSourceClaim.objects.filter(pk__in=stale_pks).delete()
        # 锁键顺序一致。冲突时等待对方事务提交；同月更正及同人已核准的周期性领取可复用。
        PayrollSourceClaim.objects.bulk_create(
            [
                PayrollSourceClaim(
                    group=group,
                    detail_key=key,
                    source_month=source,
                    recurring=recurring,
                    first_row=row,
                )
                for key, (row, source, recurring) in sorted(wanted.items())
            ],
            ignore_conflicts=True,
            batch_size=500,
        )
        owners = _owners(group, wanted)
        if any(
            key not in owners
            or not may_reuse(owners[key], row.person_id, close.month, source, recurring)
            for key, (row, source, recurring) in wanted.items()
        ):
            raise HttpError(409, "专项审批或五险实缴明细已被其他工资月或人员认领")
