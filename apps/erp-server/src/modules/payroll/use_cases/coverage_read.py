"""按归属月查询实际费用、办理证据和风险；预检行永远不视为已入账。"""

import csv
from collections import defaultdict
from datetime import timedelta
from hashlib import sha256
from io import StringIO

from ninja.errors import HttpError

from ..models import PayrollEntity, PayrollStatutoryRow
from ..models.benefit_coverage import CoverageBill, CoverageNotice, CoverageProfile, CoverageTask
from .coverage_common import (
    authorize,
    current_day,
    money,
    month_start,
    month_text,
    outcome,
    period,
    period_end,
    policy,
)
from .coverage_facts import desired, plan, read_facts
from .coverage_history import fund_requirements
from .statutory_batches_read import fund_differences, fund_payments


def risk(code, pid=None, entity=None, ref=None):
    return {"code": code, "person_id": pid, "entity_id": entity, "source_id": ref}


def fund_alerts(month, cfg):
    paid = {(r.entity_id, r.person_id, r.kind): r for r in fund_payments(fee_month=month)}
    mapping, required = fund_requirements(month)
    missing, extra = fund_differences(paid, mapping, required)
    alerts = [risk("FUND_MISSING", pid, ent) for ent, pid in sorted({k[:2] for k in missing})]
    tolerance = cfg.get("variance_amount")
    if tolerance is None:
        alerts.append(risk("VARIANCE_RULE_UNCONFIRMED"))
    else:
        tolerance = money(tolerance)
    alerts.extend(risk("FUND_OVERPAID", k[1], k[0], paid[k].batch_id) for k in sorted(extra))

    def summed(rows):
        by_person = {}
        for row in rows:
            key = (row.entity_id, row.person_id)
            old = by_person.get(key, (0, 0, None))
            by_person[key] = (old[0] + row.personal, old[1] + row.employer, row.batch_id)
        return by_person

    last = summed(fund_payments(fee_month=period(month - timedelta(days=1))))
    for k, total in summed(paid.values()).items():
        if (
            tolerance is not None
            and k in last
            and any(abs(n - old) > tolerance for n, old in zip(total[:2], last[k][:2], strict=True))
        ):
            alerts.append(risk("FUND_AMOUNT_VARIANCE", k[1], k[0], total[2]))
    categories = {
        "name_mismatch": "FUND_NAME_MISMATCH",
        "invalid_name": "FUND_NAME_MISMATCH",
        "duplicate_identity_document": "FUND_DOCUMENT",
        "ambiguous_person": "FUND_DOCUMENT",
        "candidate_identity_incomplete": "FUND_DOCUMENT",
        "invalid_document": "FUND_DOCUMENT",
        "duplicate_fund_record": "FUND_DOCUMENT",
        "person_not_found": "FUND_OVERPAID",
        "inactive_fund_overpayment": "FUND_OVERPAID",
    }
    # 同文件重复预检可能是主库核正后的重试；只取同来源同一行的最新核验。
    rows = (
        PayrollStatutoryRow.objects.filter(
            file__batch__fee_month=month, file__template__startswith="FUND_"
        )
        .order_by("file__batch__entity_id", "file__fingerprint", "number", "-file__batch_id")
        .distinct("file__batch__entity_id", "file__fingerprint", "number")
        .values_list("issue", "person_id", "candidate_ids", "file__batch__entity_id", "pk")
    )
    for issue, pid, candidates, ent, pk in rows:
        if issue in categories:
            alerts.append(
                risk(
                    categories[issue],
                    pid or (candidates[0] if len(candidates) == 1 else None),
                    ent,
                    pk,
                )
            )
    ledger = [
        {
            "person_id": row.person_id,
            "entity_id": row.entity_id,
            "personal": str(row.personal),
            "employer": str(row.employer),
            "source_id": row.batch_id,
            "type": row.kind,
        }
        for row in paid.values()
    ]
    return alerts, ledger


def liability_alerts(month, day, cfg):
    # 不以今天的主库状态给过去月份制造风险。
    if month != period(day):
        return []
    rows, issues, facts = plan("LIABILITY", day, cfg)
    result = [risk(i["code"], i["person_id"]) for i in issues]
    for r in rows:
        if r["action"] == "ADD":
            result.append(risk("LIABILITY_UNINSURED", r["person_id"], r["entity_id"]))
        elif r["action"] == "STOP":
            result.append(risk("LIABILITY_NOT_CANCELLED", r["person_id"], r["entity_id"]))
    # 缺少最后工作日时不能自动开具减员清单，但不能吞「已离职仍在保」的预警。
    known = {r["person_id"] for r in result if r["code"] == "LIABILITY_NOT_CANCELLED"}
    for pid, owner in CoverageProfile.objects.filter(kind="LIABILITY", state="ACTIVE").values_list(
        "person_id", "entity_id"
    ):
        if (
            facts.get(pid, {}).get("eligibility") in ("LEFT", "FULL_TIME", "TRANSFER_ONLINE")
            and pid not in known
        ):
            result.append(risk("LIABILITY_NOT_CANCELLED", pid, owner))
    cutoff, lead = cfg.get("cutoff_day"), cfg.get("warn_before_days")
    if (
        type(cutoff) is not int
        or type(lead) is not int
        or not 1 <= cutoff <= 31
        or not 0 <= lead < cutoff
    ):
        result.append(risk("CUTOFF_UNCONFIRMED"))
    elif day.day >= min(cutoff, period_end(month).day) - lead:
        for ent in set(cfg["source_entities"].values()):
            if (
                not CoverageBill.objects.filter(
                    entity_id=ent, month=month, status="CONFIRMED"
                ).exists()
                or CoverageTask.objects.filter(
                    profile__kind="LIABILITY",
                    profile__entity_id=ent,
                    batch_month__lte=month,
                    status__in=("FAILED", "PENDING", "SUBMITTED"),
                ).exists()
            ):
                result.append(risk("LIABILITY_BILL_UNCONFIRMED", entity=ent))
    return result


def _display_state(
    kind: str, state: str, task_pair: tuple[str, str] | None, eligibility: str
) -> str:
    action = task_pair[0] if task_pair else ""
    if kind == "LIABILITY":
        if action == "ADD":
            return "PENDING_INSURE"
        if action == "STOP":
            return "PENDING_CANCEL"
        if state == "ACTIVE":
            return "INSURED"
        if state == "STOPPED":
            return "CANCELLED"
        if eligibility == "OFFLINE_INTERN":
            return "SHOULD_INSURE"
        return "NONE"
    if action == "ADD":
        return "PENDING_ADD"
    if action == "STOP":
        return "PENDING_STOP"
    if action == "DEFER":
        return "PENDING_DEFER"
    if action == "BACKPAY":
        return "PENDING_BACKPAY"
    return state


def profile_rows(profiles, facts):
    from .coverage_common import profile_note

    outstanding = {
        pid: (action, status)
        for pid, action, status in CoverageTask.objects.filter(
            profile__in=profiles, status__in=("PENDING", "SUBMITTED", "FAILED")
        ).values_list("profile_id", "action", "status")
    }
    incidents_by_pid = defaultdict(list)
    if profiles:
        from ..models.benefit_coverage import CoverageIncidentRecord

        for inc in CoverageIncidentRecord.objects.filter(profile__in=profiles).order_by("-pk"):
            incidents_by_pid[inc.profile_id].append(
                {
                    "id": inc.pk,
                    "note": inc.note,
                    "attachment_name": inc.attachment_name,
                    "fingerprint": inc.fingerprint,
                    "archive": inc.archive_state,
                    "created_at": inc.created_at,
                }
            )
    result = []
    for p in profiles:
        f = facts.get(p.person_id, {})
        pair = outstanding.get(p.pk)
        result.append(
            {
                **f,
                "id": p.pk,
                "person_id": p.person_id,
                "entity_id": p.entity_id,
                "entity_name": p.entity.name,
                "entity_enabled": p.entity.is_enabled,
                "workflow_state": "/".join(pair or ()),
                "display_state": _display_state(p.kind, p.state, pair, f.get("eligibility", "")),
                "note": profile_note(p),
                "incidents": incidents_by_pid[p.pk],
                "version": p.version,
                "state": p.state,
                "start_month": p.start_month,
                "stop_month": p.stop_month,
                "effective_on": p.effective_on,
                "city": p.city,
                "account_tail": p.account_tail,
                "base": str(p.base) if p.base is not None else None,
                "personal_rate": str(p.personal_rate) if p.personal_rate is not None else None,
                "employer_rate": str(p.employer_rate) if p.employer_rate is not None else None,
                "created_at": p.created_at,
            }
        )
    return result


def person_options(actor, *, kind, keyword=""):
    from django.db.models import Q

    from modules.hr.models import Person

    authorize(actor, kind, "read")
    qs = Person.objects.exclude(employee_no="").only("person_id", "name", "employee_no")
    kw = (keyword or "").strip()
    if kw:
        qs = qs.filter(Q(name__icontains=kw) | Q(employee_no__icontains=kw))
    rows = qs.order_by("employee_no", "pk")[:100]
    return {
        "items": [
            {"person_id": p.pk, "name": p.name or "", "employee_no": p.employee_no or ""}
            for p in rows
        ]
    }


def _enrich_coverage_display(tasks, bills, alerts, ledger):
    from modules.hr.models import Person

    pids = set()
    eids = set()
    for t in tasks:
        pids.add(t["person_id"])
        eids.add(t["entity_id"])
    for b in bills:
        eids.add(b["entity_id"])
        for line in b["lines"]:
            pids.add(line["person_id"])
    for a in alerts:
        if a.get("person_id"):
            pids.add(a["person_id"])
        if a.get("entity_id"):
            eids.add(a["entity_id"])
    for row in ledger:
        pids.add(row["person_id"])
        eids.add(row["entity_id"])
    person_map = (
        {
            pid: (name or "", emp_no or "")
            for pid, name, emp_no in Person.objects.filter(pk__in=pids).values_list(
                "pk", "name", "employee_no"
            )
        }
        if pids
        else {}
    )
    entity_map = (
        dict(PayrollEntity.objects.filter(pk__in=eids).values_list("pk", "name")) if eids else {}
    )
    for t in tasks:
        name, emp_no = person_map.get(t["person_id"], ("", ""))
        t["person_name"] = name
        t["employee_no"] = emp_no
        t["entity_name"] = entity_map.get(t["entity_id"], "")
    for b in bills:
        b["entity_name"] = entity_map.get(b["entity_id"], "")
        for line in b["lines"]:
            name, emp_no = person_map.get(line["person_id"], ("", ""))
            line["person_name"] = name
            line["employee_no"] = emp_no
    for a in alerts:
        pid, eid = a.get("person_id"), a.get("entity_id")
        name, emp_no = person_map.get(pid, ("", "")) if pid else ("", "")
        a["person_name"] = name
        a["employee_no"] = emp_no
        a["entity_name"] = entity_map.get(eid, "") if eid else ""
    for row in ledger:
        name, emp_no = person_map.get(row["person_id"], ("", ""))
        row["person_name"] = name
        row["employee_no"] = emp_no
        row["entity_name"] = entity_map.get(row["entity_id"], "")


def workspace(actor, *, kind, month, person_id=None, search="", offset=0, limit=50):
    from django.db.models import Q

    from modules.hr.models import Person

    authorize(actor, kind)
    m, day = month_start(month), current_day()
    if not 0 <= offset <= 100000 or not 1 <= limit <= 100:
        raise HttpError(422, "分页无效")
    try:
        cfg = policy(kind, m)
    except HttpError:
        cfg = {}
    kw = (search or "").strip()
    matched_pids = None
    if kw and not person_id:
        q = Q(name__icontains=kw) | Q(employee_no__icontains=kw)
        if kw.isascii() and kw.isdigit():
            kw_pk = int(kw)
            if 0 < kw_pk < 2**63:
                q |= Q(pk=kw_pk)
        matched_pids = set(Person.objects.filter(q).values_list("pk", flat=True))
    ps = CoverageProfile.objects.filter(kind=kind).select_related("entity").order_by("pk")
    if person_id:
        ps = ps.filter(person_id=person_id)
    elif matched_pids is not None:
        ps = ps.filter(person_id__in=matched_pids)
    ts = (
        CoverageTask.objects.filter(profile__in=ps, batch_month=m)
        .select_related("profile")
        .prefetch_related("receipts")
        .order_by("-pk")
    )
    bs = (
        CoverageBill.objects.filter(month=m).prefetch_related("lines__profile").order_by("-pk")
        if kind == "LIABILITY"
        else CoverageBill.objects.none()
    )
    if person_id:
        bs = bs.none()  # 人员详情绝不顺带披露同主体其他人的账单。
    elif matched_pids is not None:
        bs = bs.filter(lines__profile__person_id__in=matched_pids).distinct()
    profiles = list(ps[offset : offset + limit])
    profiles = profile_rows(profiles, read_facts(day, person_ids=[p.person_id for p in profiles]))
    alerts, ledger = (
        fund_alerts(m, cfg)
        if kind == "FUND"
        else (liability_alerts(m, day, cfg) if cfg else [], [])
    )
    if not cfg:
        alerts.insert(0, risk("POLICY_UNCONFIRMED"))
    if person_id:
        alerts = [a for a in alerts if a["person_id"] == person_id]
        ledger = [r for r in ledger if r["person_id"] == person_id]
    elif matched_pids is not None:
        alerts = [a for a in alerts if a["person_id"] in matched_pids]
        ledger = [r for r in ledger if r["person_id"] in matched_pids]
    tasks = [
        {
            "id": t.pk,
            "person_id": t.profile.person_id,
            "entity_id": t.profile.entity_id,
            "action": t.action,
            "status": t.status,
            "round": t.round,
            "source": t.source,
            "event_on": t.event_on,
            "fee_month": t.fee_month,
            "effective_on": t.effective_on,
            "version": t.version,
            "receipts": [
                {
                    "id": e.pk,
                    "version": e.task_version,
                    "archive": e.archive_state,
                    "outcome": e.outcome,
                    "fingerprint": e.fingerprint,
                }
                for e in t.receipts.all()
            ],
        }
        for t in ts[offset : offset + limit]
    ]
    bills = [
        {
            "id": b.pk,
            "entity_id": b.entity_id,
            "status": b.status,
            "source": b.source_kind,
            "fingerprint": b.source_digest,
            "version": b.version,
            "lines": [
                {
                    "person_id": line.profile.person_id,
                    "premium": str(line.premium),
                    "refund": str(line.refund),
                }
                for line in b.lines.all()
            ],
        }
        for b in bs[offset : offset + limit]
    ]
    notices = (
        CoverageNotice.objects.filter(kind=kind, day__gte=m, day__lte=period_end(m)).order_by("-pk")
        if not person_id
        else CoverageNotice.objects.none()
    )
    from modules.organization.models import Organization

    all_entities = (
        list(PayrollEntity.objects.filter(is_enabled=True).order_by("pk").values("id", "name"))
        if not person_id
        else []
    )
    companies = (
        [
            {"id": c.pk, "name": c.organization_name}
            for c in Organization.objects.filter(
                organization_type="COMPANY", status="ACTIVE"
            ).order_by("pk")
        ]
        if not person_id
        else []
    )
    paged_alerts = alerts[offset : offset + limit]
    paged_ledger = ledger[offset : offset + limit]
    _enrich_coverage_display(tasks, bills, paged_alerts, paged_ledger)
    return {
        "version": cfg.get("version"),
        "rule_config": cfg if (cfg and not person_id) else None,
        "profiles": profiles,
        "tasks": tasks,
        "bills": bills,
        "alerts": paged_alerts,
        "fund_ledger": paged_ledger,
        "notices": list(
            notices.values("id", "day", "code", "count", "status", "attempts", "error")[
                offset : offset + limit
            ]
        ),
        "count": max(ps.count(), ts.count(), bs.count(), len(alerts), len(ledger), notices.count()),
        "entities": list(
            PayrollEntity.objects.filter(
                pk__in=set(cfg.get("source_entities", {}).values()), is_enabled=True
            )
            .order_by("pk")
            .values("id", "name")
        )
        if not person_id
        else [],
        "all_entities": all_entities,
        "companies": companies,
    }


EXPORT_FIELDS = {
    "employee_no",
    "name",
    "entity_name",
    "action",
    "event_on",
    "round",
    "location",
    "department",
    "position",
    "document_tail",
    "document_number",
    "work_no",
    "employment_type",
}


def export_data(kind, month, entity_id, round):
    cfg = policy(kind, month)
    if entity_id not in cfg["source_entities"].values():
        raise HttpError(409, "未确认的保障主体")
    cols = cfg.get("change_columns")
    if (
        not isinstance(cols, dict)
        or not {"employee_no", "action"} <= set(cols) <= EXPORT_FIELDS
        or not all(isinstance(v, str) and v.strip() and len(v) <= 80 for v in cols.values())
        or len(cols) != len(set(cols.values()))
    ):
        raise HttpError(409, "当月增减员导出样板未发布或包含未经授权的列")
    tasks = (
        CoverageTask.objects.filter(
            profile__kind=kind,
            profile__entity_id=entity_id,
            batch_month=month,
            status__in=("PENDING", "SUBMITTED", "FAILED"),
        )
        .select_related("profile__entity")
        .order_by("profile__person_id", "pk")
    )
    if round:
        tasks = tasks.filter(round=round)
    tasks = list(tasks)
    day = current_day()
    if tasks:
        ids = [t.profile.person_id for t in tasks]
        live_cfg = policy(kind, day)
        proposals, _, facts = plan(kind, day, live_cfg, person_ids=ids)
        valid = {r["source_key"] for r in proposals}
        enabled = set(PayrollEntity.objects.filter(is_enabled=True).values_list("pk", flat=True))
        for t in tasks:
            if t.source != "MANUAL" and t.source_key not in valid:
                raise HttpError(409, "待办的主库依据已变化，请重新预检后导出")
            if t.action in ("ADD", "DEFER") and (
                t.profile.person_id not in facts
                or desired(kind, facts[t.profile.person_id], live_cfg, enabled)[0] != entity_id
            ):
                raise HttpError(409, "增员人员或归属已变化，不能导出过期名单")
    else:
        facts = {}
    plain_docs: dict[int, str] = {}
    if "document_number" in cols and tasks:
        from ..models import PayrollPersonIdentity
        from .payroll_identity import decrypt_id_number, id_number_digest_for_lookup

        target_pids = {t.profile.person_id for t in tasks}
        ident_map = {
            ident.person_id: ident
            for ident in PayrollPersonIdentity.objects.filter(person_id__in=target_pids)
        }
        for pid in sorted(target_pids):
            ident = ident_map.get(pid)
            if ident is None:
                raise HttpError(
                    409, f"待导出人员 #{pid} 缺少已核验身份证件密文，无法导出完整证件号"
                )
            plain = decrypt_id_number(ident)
            if id_number_digest_for_lookup(plain) != ident.id_number_digest:
                raise HttpError(409, f"待导出人员 #{pid} 的身份证件密文校验异常")
            plain_docs[pid] = plain
    f = StringIO(newline="")
    writer = csv.writer(f)

    def safe(v):
        text = str(v or "")
        return (
            "'" + text
            if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n"))
            else text
        )

    writer.writerow([safe(v) for v in cols.values()])
    for t in tasks:
        row = {
            **facts.get(t.profile.person_id, {}),
            "document_number": plain_docs.get(t.profile.person_id, ""),
            "entity_name": t.profile.entity.name,
            "action": t.action,
            "event_on": t.event_on.isoformat(),
            "round": t.round,
        }
        writer.writerow([safe(row.get(k)) for k in cols])
    text = "﻿" + f.getvalue()
    return text, sha256(text.encode()).hexdigest(), len(tasks)


def export_meta(user, kind, *, month, entity_id, round=None):
    from .payroll_audit import record_payroll_sensitive_audit

    m = month_start(month)
    cfg = policy(kind, m)
    include_plain_doc = "document_number" in (cfg.get("change_columns") or {})
    _, fp, count = export_data(kind, m, entity_id, round)
    record_payroll_sensitive_audit(
        actor=user,
        action="coverage.roster_exported",
        object_type="coverage_export",
        object_id=f"{kind}:{month_text(m)}:{entity_id}",
        detail={
            "kind": kind,
            "month": month_text(m),
            "entity_id": entity_id,
            "round": round,
            "row_count": count,
            "include_plaintext_id": include_plain_doc,
        },
        export_sha256=fp,
    )
    return outcome(
        status="EXPORTED",
        fingerprint=fp,
        count=count,
        export_kind=kind,
        month=month_text(m),
        entity_id=entity_id,
        round=round,
    )
