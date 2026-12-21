"""财务办理边界：快照、乐观版本、每月写锁、跨期 PM 串行过账与受控导出。"""

import csv
import hashlib
import io
import json
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, localcontext
from functools import wraps
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.models import F, Q
from django.utils import timezone
from ninja.errors import HttpError
from pydantic import ValidationError

from ..models import MonthlyPayrollDraft, PayrollAttendanceCycle
from ..models.commissions import (
    ProfitCommissionAllocation,
    ProfitCommissionBatch,
    ProfitCommissionClaim,
    ProfitCommissionCompletion,
    ProfitCommissionLossEntry,
    ProfitCommissionResult,
    ProfitCommissionRevision,
)
from ..schemas_commissions import CommissionConfirmIn, CommissionInputs, CommissionTrialIn
from .commission_calculation import ROLES, ZERO, calculate, prepare_lines, text, unique
from .commission_evidence import load_cost_evidence
from .commission_performance import completed_salary_results, manual_items, salary_results
from .monthly_adjustments import touch_draft
from .payroll_access import require_payroll_permission
from .payroll_audit import record_payroll_sensitive_audit

VIEW = "payroll.view_profit_commissions"
MANAGE = "payroll.manage_profit_commissions"
CONFIRM = "payroll.confirm_profit_commissions"
EXPORT = "payroll.export_profit_commissions"
ZONE = ZoneInfo("Asia/Shanghai")


def authorize(actor, code):
    user = require_payroll_permission(actor, VIEW)
    if code != VIEW:
        require_payroll_permission(actor, code)
    return user


def period(month):
    try:
        first = date.fromisoformat(month + "-01")
    except (TypeError, ValueError):
        raise HttpError(422, "归属月须为 YYYY-MM") from None
    if first.year < 1000 or first.strftime("%Y-%m") != month:
        raise HttpError(422, "归属月无效")
    return first, (first - timedelta(days=1)).replace(day=20), first.replace(day=20)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def _validate(schema, args):
    try:
        return schema.model_validate(args).model_dump(mode="json")
    except ValidationError:
        raise HttpError(422, "提成核算参数不合法，请核对金额、人员、依据与版本") from None


def _atomic(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        try:
            with transaction.atomic():
                return fn(*args, **kwargs)
        except IntegrityError:
            raise HttpError(409, "已有相同认领、流水或请求；请刷新后核实") from None

    return run


def _past(month, pids):
    rows = (
        ProfitCommissionLossEntry.objects.filter(person_id__in=pids, month__lt=month)
        .order_by("person_id", "-month")
        .distinct("person_id")
    )
    return {r.person_id: r for r in rows}


def _legacy_months():
    return {
        key
        for key, v in settings.PAYROLL_MONTHLY_SOURCE_RELEASES.items()
        if isinstance(v, dict) and "performance" in v
    }


def _snapshot(month, inputs):
    from modules.annotation import services as annotation

    first, start, end = period(month)
    source = annotation.profit_commission_sources(start=start, end_exclusive=end)
    lines, issues = prepare_lines(source, load_cost_evidence(month, inputs["cost_evidence_sha256"]))
    controls = unique(inputs["openings"], lambda r: r["person_id"])
    pm_splits = {
        s["project_id"]: [r["person_id"] for r in s["shares"]]
        for s in inputs["splits"]
        if s["role"] == "PM"
    }
    pids = {pid for line in lines for pid in pm_splits.get(line["project_id"], line["roles"]["PM"])}
    if controls.keys() - pids:
        raise HttpError(422, "期初只能提供给当期实际承担项目的 PM")
    previous = _past(first, pids)
    missing_opening_pids = pids - previous.keys() - controls.keys()
    phase1_previous = {}
    if missing_opening_pids:
        from ..models import PayrollPmLossMonthlyEntry

        phase1_previous = {
            r.person_id: r
            for r in PayrollPmLossMonthlyEntry.objects.filter(
                person_id__in=missing_opening_pids, month__lt=first
            )
            .order_by("person_id", "-month")
            .distinct("person_id")
        }
    legacy = _legacy_months()
    if pids:
        pending = (
            ProfitCommissionRevision.objects.filter(
                batch__month__lt=first,
                batch__confirmed_at__isnull=True,
                version=F("batch__version"),
            )
            .order_by("batch__month")
            .values_list("batch__month", "snapshot__pm_people")
        )
        for pending_month, pending_pids in pending:
            if pending_month.strftime("%Y-%m") not in legacy and pids.intersection(
                pending_pids or ()
            ):
                issues.append(f"{pending_month:%Y-%m} 的同一 PM 仍有待确认试算，不能跳过该期结转")
    if month in legacy:
        issues.append("本月已有一期应急绩效发布件（含已扣亏损结果），不能再自动确认计提")
    if ProfitCommissionLossEntry.objects.filter(person_id__in=pids, month__gt=first).exists():
        issues.append("该 PM 已有后续月份结转，不能倒序插入本期期初")

    def opening(pid):
        last = previous.get(pid)
        after_manual = last and any(last.month.strftime("%Y-%m") < m < month for m in legacy)
        if last and not after_manual:
            if pid in controls:
                raise HttpError(409, "已有历史结转流水，不接受手工覆盖期初")
            return Decimal(last.closing), f"loss:{last.pk}:{last.month:%Y-%m}"
        if pid in controls:
            item = controls[pid]
            return Decimal(item["balance"]), item["basis"]
        if not after_manual and (p1 := phase1_previous.get(pid)) is not None:
            return Decimal(p1.ending_balance), f"phase1-loss:{p1.pk}:{p1.month:%Y-%m}"
        return None, "应急导入后须重新核定余额" if after_manual else "缺少期初"

    projects, losses, allocations, amounts = calculate(lines, inputs, opening, issues)
    refs = manual_items(first, inputs, amounts, allocations, issues)
    exact_rows = {}
    results = salary_results(first, amounts, refs, inputs, issues, exact_rows=exact_rows)
    if not lines and not results:
        issues.append("本期没有可确认的项目或核定工资事实")
    claims = {(row["source"], role) for row in lines for role in ROLES}
    claims.update((r["source"], r["role"]) for r in allocations)
    occupied = ProfitCommissionClaim.objects.filter(source__in={s for s, _ in claims}).values_list(
        "source", "role"
    )
    if claims.intersection(occupied):
        issues.append("已有其他批次认领该开票、试标或成果补贴，不能重复计提")
    subjects = defaultdict(list)
    detail = []
    for r in lines:
        subjects[r["subject"]].append({"share": text(r["cost_share"]), "costs": r["basis_costs"]})
        detail.append(
            {
                k: v
                for k, v in r.items()
                if k not in {"roles", "quality", "cost_share", "basis_costs"}
            }
        )
    # 同一验收分多月开票时必须沿用同一笔完整成本；不能按不同版本重复或超额摊销。
    if subjects:
        for rev in (
            ProfitCommissionRevision.objects.filter(
                batch__confirmed_at__isnull=False,
                version=F("batch__version"),
                snapshot__subjects__has_any_keys=list(subjects),
            )
            .only("snapshot")
            .order_by("batch__month", "pk")
        ):
            for subject in sorted(subjects.keys() & rev.snapshot["subjects"].keys()):
                old = rev.snapshot["subjects"][subject]
                if any(r["costs"] != subjects[subject][0]["costs"] for r in old):
                    issues.append(f"{subject} 的成本基数与已确认分期不同，请财务复核")
                subjects[subject].extend(
                    {**r, "historical": True} for r in old if not r.get("historical")
                )
        for subject, rows in subjects.items():
            if (
                all(r["share"] is not None for r in rows)
                and sum(Decimal(r["share"]) for r in rows) > 1
            ):
                issues.append(f"{subject} 跨开票累计超过本次验收金额")
    parents = defaultdict(list)
    for project in projects:
        parents[project["parent_id"]].append(project)
    totals = [
        {
            "parent_id": pid,
            "name": pp[0]["parent_name"],
            **{
                col: sum((p[col] for p in pp), ZERO)
                if all(p[col] is not None for p in pp)
                else None
                for col in ("income", "profit")
            },
        }
        for pid, pp in parents.items()
    ]
    return _json(
        {
            "lines": detail,
            "projects": projects,
            "parents": totals,
            "losses": losses,
            "allocations": allocations,
            "results": results,
            "issues": list(dict.fromkeys(issues)),
            "claims": sorted(claims),
            "pm_people": sorted(pids),
            "subjects": dict(subjects),
            "exact_rows": exact_rows,
            "role_evidence": [
                {"line": r["line"], "roles": r["roles"], "quality": r["quality"]} for r in lines
            ],
        }
    )


def _json(value):
    if isinstance(value, Decimal):
        return text(value)
    if isinstance(value, dict):
        return {str(k): _json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json(v) for v in value]
    return value


def _compute(month, inputs):
    with localcontext() as ctx:
        ctx.prec = 38
        return _snapshot(month, inputs)


def _publications(month):
    # 一个查询选出同一版的人员集合、值及版本；不能读到草稿，也不能把相邻版本拼起来。
    return (
        ProfitCommissionRevision.objects.filter(
            batch__month=month, batch__confirmed_at__isnull=False
        )
        .filter(Q(version=F("batch__version")) | Q(completion__isnull=False))
        .order_by("-version")
    )


def _compute_completion(batch, inputs, *, target_version):
    prev_rev = _publications(batch.month).only("version", "snapshot").first()
    previous = prev_rev.version
    prev_snap = prev_rev.snapshot
    rows = prev_snap["results"]
    issues = []
    with localcontext() as ctx:
        ctx.prec = 38
        results, row_versions, exact_rows = completed_salary_results(
            batch.month,
            rows,
            inputs,
            issues,
            base_version=batch.version,
            target_version=target_version,
            prior_versions=prev_snap.get("row_versions") or {},
            prior_exact=prev_snap.get("exact_rows") or {},
        )
    return {
        "project_version": batch.version,
        "previous_version": previous,
        "results": results,
        "row_versions": row_versions,
        "exact_rows": exact_rows,
        "issues": issues,
    }


def _completion_window(month, *, lock=False):
    # 与算薪关账同序锁定考勤周期、工资草稿。不创建/封口考勤，也不改只读历史工资。
    cycles = PayrollAttendanceCycle.objects.filter(month=month)
    drafts = MonthlyPayrollDraft.objects.all()
    if lock:
        cycles, drafts = cycles.select_for_update(), drafts.select_for_update()
    cycle = cycles.only("pk").first()
    if not cycle:
        return None, "请先建立本月考勤周期，再确认绩效补充"
    draft = drafts.filter(cycle=cycle).first()
    if draft and draft.state == MonthlyPayrollDraft.State.LOCKED:
        return None, "本月工资已归档，请联系有权限的人员发起更正后再确认补充绩效"
    return draft, None


def _view(month, rev=None):
    _, start, end = period(month)
    keys = ("lines", "projects", "parents", "losses", "allocations", "results", "issues")
    snap, status, project_version, can_confirm = {}, "PENDING", None, False
    if rev:
        batch = rev.batch
        snap = rev.snapshot
        completion = "project_version" in snap
        if completion:
            # 补充版不复制或改写项目明细；下钻永久指向原项目过账版。
            base = batch.revisions.only("snapshot").get(version=batch.version)
            snap = {**base.snapshot, **snap}
            posted = hasattr(rev, "completion")
            if not posted:
                _, blocker = _completion_window(batch.month)
                if blocker:
                    snap["issues"] = [*snap["issues"], blocker]
            project_version = batch.version
        else:
            posted = batch.confirmed_at is not None and rev.version == batch.version
            project_version = rev.version if posted else None
        status = "CONFIRMED" if posted else "REVIEW"
        can_confirm = bool(
            not posted
            and not snap["issues"]
            and timezone.localdate(timezone.now(), ZONE) >= end
            and not batch.revisions.filter(version__gt=rev.version).exists()
        )
    out_data = {k: snap.get(k, []) for k in keys}
    if rev and (out_data["losses"] or out_data["allocations"]):
        person_lookup = {
            r["person_id"]: (r.get("employee_no", ""), r.get("name", ""))
            for r in out_data["results"]
            if "person_id" in r
        }
        unresolved = {
            r["person_id"]
            for group in ("losses", "allocations")
            for r in out_data[group]
            if r.get("person_id") and r["person_id"] not in person_lookup
        }
        if unresolved:
            from modules.hr.models import Person

            for pid, emp_no, pname in Person.objects.filter(pk__in=unresolved).values_list(
                "pk", "employee_no", "name"
            ):
                person_lookup[pid] = (emp_no or "", pname or "")
        for group in ("losses", "allocations"):
            enriched = []
            for row in out_data[group]:
                emp_no, pname = person_lookup.get(row.get("person_id"), ("", ""))
                enriched.append(
                    {
                        **row,
                        "employee_no": row.get("employee_no") or emp_no,
                        "name": row.get("name") or pname,
                    }
                )
            out_data[group] = enriched
    return {
        "month": month,
        "period_start": str(start),
        "period_end_exclusive": str(end),
        "status": status,
        "version": rev.version if rev else 0,
        "revision_id": rev.pk if rev else None,
        "project_version": project_version,
        "fingerprint": rev.fingerprint if rev else "",
        "inputs": rev.inputs if rev else CommissionInputs().model_dump(),
        **out_data,
        "can_confirm": can_confirm,
    }


def get_batch(actor, month, version=None):
    authorize(actor, VIEW)
    first, *_ = period(month)
    qs = ProfitCommissionRevision.objects.filter(batch__month=first).select_related("batch")
    rev = (
        qs.filter(version=version).first()
        if version is not None
        else qs.order_by("-version").first()
    )
    if version is not None and not rev:
        raise HttpError(404, "未找到该试算版本")
    return _view(month, rev)


def _audit(actor, action, rev, **kwargs):
    record_payroll_sensitive_audit(
        actor=actor,
        action=action,
        object_type="ProfitCommissionRevision",
        object_id=rev.pk,
        detail={"version": rev.version, "fingerprint": rev.fingerprint},
        # 财务核算留在薪资限定域；普通业务日志不镜像个人提成或出件内容。
        **kwargs,
    )


@_atomic
def trial(actor, month, **kwargs):
    user = authorize(actor, MANAGE)
    first, *_ = period(month)
    data = _validate(CommissionTrialIn, kwargs)
    key, purpose = data.pop("idempotency_key"), data.pop("purpose")
    # 保留已有项目试算请求的幂等摘要，新用途有单独命名空间。
    supplement = purpose == "PERFORMANCE_COMPLETION"
    request_hash = digest([purpose, month, data] if supplement else [month, data])
    batch, _ = ProfitCommissionBatch.objects.select_for_update().get_or_create(month=first)
    replay = (
        ProfitCommissionRevision.objects.filter(actor=user, request_key=key)
        .select_related("batch")
        .first()
    )
    if replay:
        if replay.request_digest != request_hash:
            raise HttpError(409, "试算请求键已用于其他参数")
        return _view(month, replay)
    if supplement:
        if not batch.confirmed_at:
            raise HttpError(409, "请先确认原项目提成入账，再补充月薪数据")
        latest = batch.revisions.order_by("-version").values_list("version", flat=True).first()
        if data["expected_version"] != latest:
            raise HttpError(409, "绩效补充版本已变化，请先刷新")
        version = latest + 1
        snap = _compute_completion(batch, data["inputs"], target_version=version)
    else:
        if batch.confirmed_at or data["expected_version"] != batch.version:
            raise HttpError(409, "批次已确认或版本已变化")
        snap = _compute(month, data["inputs"])
        batch.version += 1
        batch.save(update_fields=["version"])
        version = batch.version
    rev = ProfitCommissionRevision.objects.create(
        batch=batch,
        version=version,
        inputs=data["inputs"],
        snapshot=snap,
        actor=user,
        request_key=key,
        request_digest=request_hash,
        fingerprint=digest([data["inputs"], snap]),
    )
    _audit(user, "COMMISSION_COMPLETION_TRIAL" if supplement else "COMMISSION_TRIAL", rev)
    return _view(month, rev)


def _confirm_completion(user, month, batch, rev, key):
    posted = getattr(rev, "completion", None)
    if posted:
        if posted.confirmed_by_id == user.pk and str(posted.confirm_key) == key:
            return _view(month, rev)
        raise HttpError(409, "该绩效补充版已确认")
    if rev.snapshot["issues"] or batch.revisions.filter(version__gt=rev.version).exists():
        raise HttpError(409, "补充绩效还有待处理的问题，或试算版本已更新")
    draft, blocker = _completion_window(batch.month, lock=True)
    if blocker:
        raise HttpError(409, blocker)
    fresh = _compute_completion(batch, rev.inputs, target_version=rev.version)
    if fresh["issues"] or digest([rev.inputs, fresh]) != rev.fingerprint:
        raise HttpError(409, "上次发布、身份或保底依据已变更，须重新试算绩效补充")
    ProfitCommissionCompletion.objects.create(revision=rev, confirmed_by=user, confirm_key=key)
    if draft:
        touch_draft(draft)
    _audit(user, "COMMISSION_COMPLETION_CONFIRM", rev)
    return _view(month, rev)


@_atomic
def confirm(actor, month, **kwargs):
    user = authorize(actor, CONFIRM)
    first, _, end = period(month)
    data = _validate(CommissionConfirmIn, kwargs)
    # 同人期初/跨月插入无可先锁的流水（首月为空），全局财务过账锁与 DB 唯一约束双重防重。
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [217, 3001])
    batch = ProfitCommissionBatch.objects.select_for_update().filter(month=first).first()
    expected = data["expected_version"]
    rev = batch.revisions.filter(version=expected).first() if batch else None
    if not rev:
        raise HttpError(409, "请按最新版本先试算再确认")
    supplement = bool(
        batch.confirmed_at and rev.version > batch.version and "project_version" in rev.snapshot
    )
    if supplement != (data["purpose"] == "PERFORMANCE_COMPLETION"):
        raise HttpError(409, "确认用途与当前版本不符，请选择项目提成入账或补充绩效")
    key = data["idempotency_key"]
    if (
        ProfitCommissionBatch.objects.filter(confirmed_by=user, confirm_key=key)
        .exclude(month=first, version=expected)
        .exists()
        or ProfitCommissionCompletion.objects.filter(confirmed_by=user, confirm_key=key)
        .exclude(revision=rev)
        .exists()
    ):
        raise HttpError(409, "确认请求键已用于其他版本")
    if supplement:
        return _confirm_completion(user, month, batch, rev, key)
    if expected != batch.version:
        raise HttpError(409, "请按最新版本先试算再确认")
    if batch.confirmed_at:
        if batch.confirmed_by_id == user.pk and str(batch.confirm_key) == data["idempotency_key"]:
            return _view(month, rev)
        raise HttpError(409, "该月已确认，不重复计提")
    if end > timezone.localdate(timezone.now(), ZONE) or rev.snapshot["issues"]:
        raise HttpError(409, "开票周期尚未结束或仍有待处理的问题")
    cycle = PayrollAttendanceCycle.objects.select_for_update().filter(month=first).first()
    draft = (
        MonthlyPayrollDraft.objects.select_for_update().filter(cycle=cycle).first()
        if cycle
        else None
    )
    if draft and draft.state == MonthlyPayrollDraft.State.LOCKED:
        raise HttpError(409, "本月工资已归档，请联系有权限的人员发起更正后再确认提成")
    fresh = _compute(month, rev.inputs)
    if fresh["issues"] or digest([rev.inputs, fresh]) != rev.fingerprint:
        raise HttpError(409, "发票、成本、责任关系、保底或亏损依据已变更，须重新试算")
    claims = ProfitCommissionClaim.objects.bulk_create(
        [ProfitCommissionClaim(revision=rev, source=s, role=r) for s, r in fresh["claims"]]
    )
    by_key = {(c.source, c.role): c for c in claims}
    ProfitCommissionAllocation.objects.bulk_create(
        [
            ProfitCommissionAllocation(
                claim=by_key[r["source"], r["role"]],
                line=r["line"],
                project_id=r["project_id"],
                person_id=r["person_id"],
                amount=r["amount"],
                basis={"description": r["basis"]},
            )
            for r in fresh["allocations"]
        ]
    )
    ProfitCommissionLossEntry.objects.bulk_create(
        [
            ProfitCommissionLossEntry(
                revision=rev,
                month=first,
                **{k: r[k] for k in ("person_id", "opening", "profit", "closing", "basis")},
            )
            for r in fresh["losses"]
        ]
    )
    ProfitCommissionResult.objects.bulk_create(
        [
            ProfitCommissionResult(
                revision=rev,
                **{
                    k: r[k]
                    for k in (
                        "person_id",
                        "employee_no",
                        "name",
                        "components",
                        "salary_columns",
                        "manager_sample",
                    )
                },
            )
            for r in fresh["results"]
        ]
    )
    batch.confirm_key, batch.confirmed_by, batch.confirmed_at = (
        data["idempotency_key"],
        user,
        timezone.now(),
    )
    batch.save(update_fields=["confirm_key", "confirmed_by", "confirmed_at"])
    if draft:
        touch_draft(draft)
    rev.batch = batch
    _audit(user, "COMMISSION_CONFIRM", rev)
    return _view(month, rev)


def confirmed_performance(*, month, person_ids=None):
    if type(month) is not date or month.day != 1:
        raise ValueError("提成供数须使用归属月首日")
    latest = (
        _publications(month)
        .values_list("batch_id", "batch__version", "version", "snapshot")
        .first()
    )
    if not latest:
        return {"state": "NOT_PUBLISHED"}
    batch_id, base_version, version, snap = latest
    results = snap["results"]
    raw_versions = snap.get("row_versions") or {}
    raw_exact = snap.get("exact_rows") or {}
    wanted = None if person_ids is None else set(person_ids)
    selected = [r for r in results if wanted is None or r["person_id"] in wanted]
    return {
        "state": "CONFIRMED",
        "source_ref": f"profit-commission:{batch_id}",
        "version": version,
        "salary_month": month.strftime("%Y-%m"),
        "rows": {r["person_id"]: r["salary_columns"] for r in selected},
        "row_versions": {
            r["person_id"]: int(raw_versions.get(str(r["person_id"]), base_version))
            for r in selected
        },
        "exact_rows": {
            r["person_id"]: raw_exact[str(r["person_id"])]
            for r in selected
            if str(r["person_id"]) in raw_exact
        },
        "basis_digests": {
            r["person_id"]: digest(
                [
                    batch_id,
                    r["salary_columns"],
                    raw_exact.get(str(r["person_id"])),
                    r.get("basis", []),
                ]
            )
            for r in selected
        },
    }


def confirmed_people(month):
    return set(confirmed_performance(month=month).get("rows", {}))


def positive_manager_pool(month):
    rows = ProfitCommissionResult.objects.filter(
        revision__batch__month=month,
        revision__batch__confirmed_at__isnull=False,
        manager_sample__isnull=False,
    )
    return sorted(
        rows.values_list("person_id", "manager_sample"), key=lambda t: (-Decimal(t[1]), t[0])
    )


def receipt(actor, revision_id, code):
    authorize(actor, code)
    rev = ProfitCommissionRevision.objects.select_related("batch").filter(pk=revision_id).first()
    if not rev:
        raise HttpError(404, "未找到该版本")
    return _view(rev.batch.month.strftime("%Y-%m"), rev)


def _csv_text(v):
    s = str(v)
    return "'" + s if s.lstrip().startswith(("=", "+", "-", "@")) else s


@transaction.atomic
def export_results(actor, month):
    user = authorize(actor, EXPORT)
    first, *_ = period(month)
    rev = ProfitCommissionRevision.objects.filter(
        batch__month=first, batch__confirmed_at__isnull=False, version=F("batch__version")
    ).first()
    if not rev:
        raise HttpError(409, "仅可导出已确认的标准提成结果")
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["姓名", "员工编号", "类别", "提成"])
    labels = {
        "PM": "经理",
        "TEACHING": "经理",
        "PA": "助理",
        "QA": "质控组长",
        "QC": "质检员",
        "AWARD": "带教成果补贴",
    }
    for row in rev.snapshot["results"]:
        kinds = defaultdict(Decimal)
        with localcontext() as ctx:
            ctx.prec = 38
            for role, amount in row["components"].items():
                kinds[labels[role]] += Decimal(amount)
        for category, total in kinds.items():
            writer.writerow(
                [_csv_text(row["name"]), _csv_text(row["employee_no"]), category, text(total)]
            )
    content = "﻿" + stream.getvalue()
    sha = hashlib.sha256(content.encode()).hexdigest()
    _audit(user, "COMMISSION_EXPORT", rev, export_sha256=sha)
    return {
        "filename": f"项目提成_{month}_V{rev.version}.csv",
        "csv_content": content,
        "sha256": sha,
    }
