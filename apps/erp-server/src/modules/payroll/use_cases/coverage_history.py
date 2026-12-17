"""从成功且已归档的回执重放历史费款月；不拿当前在保状态冒充历史。"""

from collections import defaultdict
from dataclasses import replace

from django.conf import settings

from ..models.benefit_coverage import CoverageEvidence
from .coverage_common import lock_domain
from .statutory_batches_config import current_config, month_start, month_text
from .statutory_import import MAX_CANDIDATES


def history(kind, month, *, entity_id=None, person_ids=None):
    q = CoverageEvidence.objects.filter(
        outcome="SUCCESS",
        archive_state="READY",
        task__profile__kind=kind,
        task__status="SUCCESS",
        task__fee_month__lte=month,
    ).exclude(storage_path="")
    if entity_id is not None:
        q = q.filter(task__profile__entity_id=entity_id)
    if person_ids is not None:
        q = q.filter(task__profile__person_id__in=person_ids)
    q = q.order_by("task__fee_month", "task__effective_on", "task__handled_at", "pk").values_list(
        "task__profile_id",
        "task__profile__entity_id",
        "task__profile__person_id",
        "task__action",
        "task__fee_month",
        "task__effective_on",
        "pk",
        "fingerprint",
    )
    result = {}
    for profile, entity, pid, action, fee, day, evidence, fingerprint in q.iterator():
        if action == "BACKPAY" and fee != month:
            continue
        key = (entity, pid)
        row = result.setdefault(
            key,
            {
                "profile_id": profile,
                "active": False,
                "started": False,
                "stopped": False,
                "backpay": False,
                "refs": [],
            },
        )
        if action == "BACKPAY":
            row["backpay"] = True
            row["backpay_receipt"] = evidence
        else:
            row["normal_receipt"] = evidence
            row["active"] = action == "ADD"
            if fee == month:
                row["started"] |= action == "ADD"
                row["stopped"] |= action == "STOP"
        row["refs"].append([evidence, fingerprint, action, str(fee), str(day)])
    return result


def fund_requirements(fee_month, *, person_ids=None):
    """费款月内各主体、人员的应到类型。回执确认在缴或补缴时还需核对实际有额。"""
    required = defaultdict(dict)
    for owner_person, row in history("FUND", fee_month, person_ids=person_ids).items():
        kinds = required[owner_person]
        if row["active"]:
            kinds["NORMAL"] = True
        if row["backpay"]:
            kinds["BACKPAY"] = True

    # fund_owners 是经整份配置校验后的费款月名单，包含旧版显式核定人员。
    config = current_config(None, fee_month, fee_month)
    salary_by_owner = {}
    if not config.issues:
        for entry in settings.PAYROLL_STATUTORY_IMPORT_CONFIG["periods"]:
            if entry["kind"] == "FUND" and entry["fee_month"] == month_text(fee_month):
                salary_by_owner[entry["entity_id"]] = month_start(entry["salary_month"])
        for pid, owner in config.fund_owners.items():
            if person_ids is None or pid in person_ids:
                # 旧名单也用于核实封存零额行，名单本身不能证明当月实际有额。
                required[owner, pid].setdefault("NORMAL", False)
    return salary_by_owner, required


def receipt_scope(config, owner, month, *, lock):
    p = config.periods.get("FUND")
    if not p:
        return config, {}, set(), [], []
    if lock:
        lock_domain()
    records = history("FUND", month)
    issues, refs = set(), []
    memberships = defaultdict(set)
    actual, inactive = set(), set()
    for (entity, pid), row in records.items():
        in_scope = row["active"] or row["backpay"]
        if in_scope:
            memberships[pid].add(entity)
        explicit = config.fund_owners.get(pid)
        # 两份发布不能并行认领同一实缴；已封存事实也不能被发布清单覆盖。
        if (
            explicit is not None
            and (in_scope or explicit == entity)
            and owner in (explicit, entity)
        ):
            issues.add(
                "fund_roster_conflicting_sources"
                if not in_scope or explicit != entity
                else "fund_roster_duplicate_source"
            )
        if entity == owner:
            (actual if in_scope else inactive).add(pid)
            refs.append([pid, row["refs"]])
    if any(owner in owners and len(owners) > 1 for owners in memberships.values()):
        issues.add("fund_receipt_entity_conflict")
    members = p.members | actual | inactive
    if len(members) > MAX_CANDIDATES:
        issues.add("fund_roster_limit")
    effective = replace(
        config,
        periods={**config.periods, "FUND": replace(p, members=frozenset(members))},
        rules=replace(config.rules, fund_default_type="") if refs else config.rules,
    )
    data = {pid: row for (ent, pid), row in records.items() if ent == owner}
    return (
        effective,
        data,
        {pid for pid, row in data.items() if not row["active"]},
        refs,
        sorted(issues),
    )
