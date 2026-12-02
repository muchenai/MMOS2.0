"""Bounded current-fact cost discovery, independent of saved weekly reports."""

from datetime import date, timedelta
from zoneinfo import ZoneInfo

from django.db.models import Count, F, Max, OuterRef, Q, Subquery
from django.utils import timezone

from modules.hr.services import operating_position_projection
from modules.payroll.services import resolve_position_cost

from ..models import ProjectOutputFact, ProjectOutputSyncJob, ReminderIncident
from .operations.december_costs import CUTOVER, DECEMBER, JANUARY
from .output_person_types import classify_output_person
from .output_trial_scope import trial_output_filter


def _current_facts(now):
    today = timezone.localdate(now, timezone=ZoneInfo("Asia/Shanghai"))
    applicable_dates = Q(work_date__range=(today - timedelta(days=89), today))
    if today >= CUTOVER:
        applicable_dates &= ~Q(work_date__gte=DECEMBER, work_date__lt=JANUARY)
    latest = ProjectOutputSyncJob.objects.filter(
        project_id=OuterRef("project_id"),
        logical_source_id=OuterRef("logical_source_id"),
        source_version=OuterRef("source_version"),
        date_from__lte=OuterRef("work_date"),
        date_to__gte=OuterRef("work_date"),
    ).order_by("-requested_at", "-pk")
    return (
        ProjectOutputFact.objects.filter(
            trial_output_filter(),
            applicable_dates,
            record_kind="DETAIL",
            attendance_hours__gt=0,
            project__projectoutputconfiguration__source_status="CONFIGURED",
            logical_source_id=F("project__projectoutputconfiguration__logical_source_id"),
            source_version=F("project__projectoutputconfiguration__version"),
            last_job__status__in=["SUCCEEDED", "PARTIAL"],
        )
        .exclude(missing_columns__contains=["出勤工时"])
        .exclude(work_type="培训")
        .filter(
            Q(last_job__frozen_source__locator=F("project__projectoutputconfiguration__locator"))
            | ~Q(last_job__frozen_source__has_key="locator")
        )
        .alias(latest_job=Subquery(latest.values("pk")[:1]))
        .filter(last_job_id=F("latest_job"))
    )


def _batch(rows, cursor, limit):
    result = list(rows.filter(pk__gt=cursor).order_by("pk")[:limit])
    if not result and cursor:
        result = list(rows.order_by("pk")[:limit])
    return result


def _cost_issue(position_id, company_id, month):
    if not position_id:
        return "person_position_missing"
    result = resolve_position_cost(
        position_id=position_id, company_id=company_id, business_month=month
    )
    return result.reason if result.status != "available" else None


def _has_group_facts(rows, evidence, project_id):
    month = date.fromisoformat(evidence["month"])
    next_month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    rows = rows.filter(
        project_id=project_id,
        work_date__gte=month,
        work_date__lt=next_month,
        person__company_id=evidence["company_id"],
        person__position_id=evidence["position_id"],
    )
    if evidence.get("unmapped_person_id"):
        rows = rows.filter(person_id=evidence["unmapped_person_id"])
    rows = rows.exclude(person__person_type__in=["EXTERNAL", "外部"]).filter(
        Q(person_type_snapshot={}) | Q(person_type_snapshot__source_kind="internal")
    )
    revision = rows.aggregate(
        count=Count("pk"),
        newest=Max("pk"),
        fact=Max("updated_at"),
        person=Max("person__updated_at"),
    )
    basis = ":".join(str(revision[key]) for key in ("count", "newest", "fact", "person"))
    if evidence.get("verification_basis") != basis:
        evidence.update(verification_cursor=0, verification_highwater=0, verification_basis=basis)
    # Share classification with discovery, including legacy source-field conflicts.
    # Persist bounded verification progress so large conflict-only groups can recover.
    highwater = evidence.get("verification_highwater") or (
        rows.order_by("-pk").values_list("pk", flat=True).first() or 0
    )
    cursor = evidence.get("verification_cursor", 0)
    facts = list(rows.filter(pk__gt=cursor, pk__lte=highwater).order_by("pk")[:100])
    roles = operating_position_projection([fact.person_id for fact in facts if fact.person_id])
    if any(
        classify_output_person(fact, roles.get(fact.person_id, {}).get("person_type")).kind
        == "internal"
        for fact in facts
    ):
        evidence.update(verification_cursor=0, verification_highwater=0)
        return True
    cursor = facts[-1].pk if facts else highwater
    if rows.filter(pk__gt=cursor, pk__lte=highwater).exists():
        evidence.update(verification_cursor=cursor, verification_highwater=highwater)
        return True
    evidence.update(verification_cursor=0, verification_highwater=0)
    # New matching facts were not part of this proof: inspect them next sweep.
    return rows.filter(pk__gt=highwater).exists()


def reconcile_cost_reminders(*, cursor, incident_cursor, limit, now, observe):
    """Caller holds the sweep lock; discovery and incident batches each load <= limit rows."""
    current = _current_facts(now)
    facts = _batch(current, cursor, limit)
    roles = operating_position_projection([fact.person_id for fact in facts if fact.person_id])
    checked = {}
    for fact in facts:
        role = roles.get(fact.person_id, {})
        if classify_output_person(fact, role.get("person_type")).kind != "internal":
            continue
        month = fact.work_date.replace(day=1)
        position_id, company_id = role.get("position_id"), role.get("company_id")
        identity = (position_id, company_id, month)
        if identity not in checked:
            checked[identity] = _cost_issue(*identity)
        if not checked[identity]:
            continue
        label = (role.get("position_name") or "未分配岗位")[:60]
        problem = {
            "person_position_missing": "人员尚未分配岗位，请维护人员岗位映射",
            "mapping_required": "成本记录尚未映射到岗位身份，请维护岗位成本映射",
            "position_company_missing": "岗位尚未归属公司，请维护岗位公司关系",
            "position_company_mismatch": "人员公司与岗位公司不一致，请核实公司映射",
            "no_standard": "尚无当月可用成本标准，请维护该月或更早生效的岗位成本",
            "missing_standard": "当月成本标准为空，请补齐岗位成本数值",
        }.get(checked[identity], "成本标准不可用，请核实岗位成本")
        # Unmapped employees need distinct identities until HR supplies their position.
        unmapped = fact.person_id if not position_id else None
        key = f"cost:{fact.project_id}:{position_id}:{company_id}:{month}:{unmapped}"
        previous = ReminderIncident.objects.filter(key=key, resolved_at__isnull=True).first()
        observe(
            key,
            active=True,
            occurred_at=previous.last_occurred_at if previous else now,
            kind="position_cost",
            title="岗位成本待补齐",
            reason=f"{month:%Y-%m} · 岗位「{label}」{problem}。",
            project_id=fact.project_id,
            evidence={
                **(previous.evidence if previous else {}),
                "month": month.isoformat(),
                "position_id": position_id,
                "company_id": company_id,
                "unmapped_person_id": unmapped,
            },
        )
    incidents = _batch(
        ReminderIncident.objects.filter(kind="position_cost", resolved_at__isnull=True),
        incident_cursor,
        limit,
    )
    for row in incidents:
        evidence = dict(row.evidence)
        if not evidence.get("month"):
            continue
        missing = _cost_issue(
            evidence["position_id"], evidence["company_id"], date.fromisoformat(evidence["month"])
        )
        if not missing or not _has_group_facts(current, evidence, row.project_id):
            observe(
                row.key, active=False, occurred_at=now, kind="position_cost", title="", reason=""
            )
        elif evidence != row.evidence:
            row.evidence = evidence
            row.save(update_fields=["evidence"])
    return (facts[-1].pk if facts else 0, incidents[-1].pk if incidents else 0)
