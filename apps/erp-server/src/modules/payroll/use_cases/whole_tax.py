"""整月税单的原件链。首次确认占用唯一月份，更正按原件替代谱系追加已核后继事实。"""

from collections import defaultdict

from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from ..models import (
    MonthlyPayrollDraft,
    PayrollAttendanceCycle,
    PayrollCloseAction,
    PayrollCloseVersion,
    PayrollStatutoryPosting,
    PayrollStatutoryRow,
    PayrollWholeTaxRevision,
)
from .split_tax import _claimed_sources
from .split_tax_sources import B_CLASSES, source_class
from .statutory_batches_config import file_issues, month_text
from .statutory_batches_roster import collect_evidence
from .statutory_import import _allowed

CORRECT = "payroll.correct_statutory_tax"
TAX_TEMPLATES = ("TAX_A", "TAX_B1", "TAX_B2", "TAX_B3")


def tax_reference(batch):
    return f"{batch.pk}@{batch.version}:{month_text(batch.fee_month)}"


def latest_revisions(roots):
    return {
        r.posting_id: r
        for r in PayrollWholeTaxRevision.objects.filter(
            posting_id__in=roots, batch__status="CONFIRMED"
        )
        .select_related("batch")
        .order_by("posting_id", "-salary_version", "-pk")
        .distinct("posting_id")
    }


def correction_reopen(month, version):
    close = (
        PayrollCloseVersion.objects.filter(month=month)
        .select_related("draft")
        .order_by("-version")
        .first()
    )
    if version == 0:
        if close is not None:
            return None
        draft = (
            MonthlyPayrollDraft.objects.filter(cycle__month=month).select_related("cycle").first()
        )
        if (
            not draft
            or draft.state == "LOCKED"
            or draft.cycle.status != "SEALED"
            or not draft.cycle.sealed_at
        ):
            return None
        return (None, None)
    if not close or close.version != version or close.draft.state == "LOCKED":
        return None
    action = (
        PayrollCloseAction.objects.filter(
            draft_id=close.draft_id, action="REOPEN", reference=close.pk
        )
        .exclude(evidence_ref="")
        .order_by("-pk")
        .first()
    )
    if action:
        return (close, action)
    ev = close.approval_evidence if isinstance(close.approval_evidence, dict) else {}
    if ev.get("mode") == "CALCULATED_SNAPSHOT":
        return (close, None)
    return None


def _valid_tax_rows(**filters):
    return list(
        PayrollStatutoryRow.objects.filter(
            file__claimed=True,
            file__issue="",
            file__template__in=TAX_TEMPLATES,
            issue="",
            reported_tax__isnull=False,
            **filters,
        )
        .select_related("file")
        .order_by("pk")
    )


def _lineage_ids(lineage):
    if not isinstance(lineage, dict) or not lineage:
        return None
    ids = []
    for k, v in lineage.items():
        if not isinstance(k, str) or not k.isdigit() or type(v) is not int or v <= 0:
            return ()
        ids.append(v)
    return tuple(ids) if len(set(ids)) == len(ids) else ()


def correctable_postings(batch, people):
    """核定当前未锁草稿内可追加后继修订的整月税单及其当前有效原件行。"""
    if not people or batch.corrects_version is None:
        return {}
    reopened = correction_reopen(batch.salary_month, batch.corrects_version)
    if reopened is None:
        return {}
    close, _ = reopened
    upcoming_version = (close.version if close else 0) + 1
    close_rows = (
        dict(
            close.salary_rows.filter(person_id__in=people).values_list(
                "person_id", "snapshot__source_refs__tax"
            )
        )
        if close is not None
        else {}
    )
    roots = list(
        PayrollStatutoryPosting.objects.filter(
            kind="TAX",
            person_id__in=people,
            salary_month=batch.salary_month,
            fee_month=batch.fee_month,
            batch__status="CONFIRMED",
            batch__entity_id=batch.entity_id,
            batch__salary_month=batch.salary_month,
            batch__fee_month=batch.fee_month,
        ).select_related("batch")
    )
    if not roots:
        return {}
    revs_by_root = defaultdict(list)
    for rev in (
        PayrollWholeTaxRevision.objects.filter(
            posting_id__in=[p.pk for p in roots], batch__status="CONFIRMED"
        )
        .select_related("batch")
        .order_by("posting_id", "pk")
    ):
        revs_by_root[rev.posting_id].append(rev)
    wanted_row_ids = set()
    fallback_batches, fallback_people = set(), set()
    candidates = []
    for root in roots:
        revs = revs_by_root.get(root.pk, [])
        latest = revs[-1] if revs else None
        in_current_draft = (
            bool(revs)
            and revs[0].previous_batch_id is None
            and revs[0].salary_version == upcoming_version
        )
        used_in_close = False
        if close is not None and root.person_id in close_rows:
            at_close = next(
                (rv for rv in reversed(revs) if rv.salary_version <= close.version), None
            )
            expected_ref = tax_reference(at_close.batch if at_close else root.batch)
            recorded_refs = (close_rows[root.person_id] or "").split("+")
            used_in_close = expected_ref in recorded_refs
            if used_in_close and at_close is None:
                fallback_batches.add(root.batch_id)
                fallback_people.add(root.person_id)
        if not (in_current_draft if close is None else (in_current_draft or used_in_close)):
            continue
        lids = _lineage_ids(latest.lineage) if latest and latest.lineage is not None else None
        if lids == ():
            continue
        if lids is not None:
            wanted_row_ids.update(lids)
        else:
            fallback_batches.add(latest.batch_id if latest else root.batch_id)
            fallback_people.add(root.person_id)
        candidates.append((root, latest, lids))
    rows_by_id = {r.pk: r for r in _valid_tax_rows(pk__in=wanted_row_ids)} if wanted_row_ids else {}
    rows_by_batch = defaultdict(list)
    if fallback_batches and fallback_people:
        for r in _valid_tax_rows(
            file__batch_id__in=fallback_batches, person_id__in=fallback_people
        ):
            rows_by_batch[r.file.batch_id, r.person_id].append(r)
    eligible = {}
    for root, latest, lids in candidates:
        if (
            close is not None
            and not revs_by_root.get(root.pk)
            and not rows_by_batch.get((root.batch_id, root.person_id))
        ):
            continue
        if lids is not None:
            active_rows = [
                rows_by_id[i]
                for i in lids
                if i in rows_by_id and rows_by_id[i].person_id == root.person_id
            ]
            if len(active_rows) != len(lids):
                continue
        else:
            target_batch = latest.batch_id if latest else root.batch_id
            active_rows = rows_by_batch.get((target_batch, root.person_id), [])
            if not active_rows:
                continue
        if len({r.file.fingerprint for r in active_rows}) != len(active_rows):
            continue
        eligible[root.person_id] = (root, latest, active_rows)
    return eligible


def inspect_tax_replacement(entry, group, basis, taxable_wage, batch, config):
    root, latest, active_rows = entry
    period = config.periods.get("TAX") if config else None
    replaces = dict(period.tax_replaces) if period else {}
    active_by_fp = {ar.file.fingerprint: ar for ar in active_rows}
    if (
        period is not None
        and period.allow_any_source
        and not replaces
        and len(group) == 1
        and len(active_by_fp) == 1
    ):
        only_old_fp = next(iter(active_by_fp))
        if group[0].file.fingerprint != only_old_fp:
            replaces[group[0].file.fingerprint] = only_old_fp
    target_fps = []
    for r in group:
        old_fp = replaces.get(r.file.fingerprint)
        if not old_fp:
            return None, "correction_replacement_unconfirmed"
        if old_fp not in active_by_fp:
            return None, "replaced_tax_source_not_active"
        target_fps.append(old_fp)
    if len(set(target_fps)) != len(target_fps):
        return None, "duplicate_tax_replacement"
    if not basis:
        return None, "original_whole_tax_not_in_reopened_version"
    carried = [ar for fp, ar in active_by_fp.items() if fp not in set(target_fps)]
    if carried and not current_tax_sources(
        [(ar.file.fingerprint, ar.file.template) for ar in carried],
        batch,
        basis.tax_type,
        config,
    ):
        return None, "unreplaced_tax_source_incompatible"
    effective_rows = [*carried, *group]
    if len({er.file.fingerprint for er in effective_rows}) != len(effective_rows):
        return None, "duplicate_tax_source"
    for er in effective_rows:
        if er.file.template in B_CLASSES and B_CLASSES[er.file.template] != basis.tax_type:
            return None, "unreplaced_tax_source_incompatible"
    has_labor = any(er.file.template in ("TAX_B2", "TAX_B3") for er in effective_rows)
    if has_labor:
        if any(er.file.template == "TAX_B1" for er in effective_rows):
            return None, "unreplaced_tax_source_incompatible"
        wages = {
            er.reported_wage for er in effective_rows if er.file.template in ("TAX_B2", "TAX_B3")
        }
        if None in wages or len(wages) != 1:
            return None, "unreplaced_tax_source_incompatible"
        if taxable_wage is not None and next(iter(wages)) != taxable_wage:
            return None, "unreplaced_tax_source_incompatible"
    lineage = {
        **{str(ar.pk): ar.pk for ar in carried},
        **{str(active_by_fp[replaces[r.file.fingerprint]].pk): r.pk for r in group},
    }
    previous_batch = latest.batch if latest else root.batch
    return (root, previous_batch, effective_rows, lineage), None


def new_whole_revision(
    batch,
    root,
    basis,
    personal,
    effective_rows,
    salary_version,
    reopen_action,
    *,
    previous_batch=None,
    lineage=None,
):
    if not basis:
        raise HttpError(409, "当前整月税类、主体或证件依据不完整")
    wages = {r.reported_wage for r in effective_rows if r.file.template in ("TAX_B2", "TAX_B3")}
    if len(wages) > 1 or None in wages:
        raise HttpError(409, "整月劳务原件的报税工资不一致")
    if lineage is None:
        lineage = {str(r.pk): r.pk for r in effective_rows}
    return PayrollWholeTaxRevision(
        posting=root,
        batch=batch,
        salary_version=salary_version,
        previous_batch=previous_batch,
        lineage=lineage,
        reopen_action=reopen_action,
        tax_type=basis.tax_type,
        document_digest=basis.document_digest,
        basis_digest=basis.fingerprint,
        personal=personal,
        reported_wage=next(iter(wages), None),
    )


def current_tax_sources(sources, batch, tax_type, config):
    for fp, template in sources:
        if file_issues(config, template, fp) or not _allowed(
            template, batch.entity_id, config.rules
        ):
            return False
        declared = config.periods["TAX"].tax_types.get(fp)
        if (template != "TAX_A" or declared) and source_class(template, declared) != tax_type:
            return False
    return bool(sources)


@sensitive_variables()
def confirmed_whole_taxes(month, roots):
    """返回可用事实或保留占用的待核状态；支持月中换主体跨主体个税自动汇总。"""
    roots = list(
        roots.filter(kind="TAX").select_related("batch").order_by("batch__entity_id", "pk")
    )
    if not roots:
        return {}
    revisions = latest_revisions([r.pk for r in roots])
    by_period = defaultdict(list)
    roots_by_person = defaultdict(list)
    for root in roots:
        roots_by_person[root.person_id].append(root)
        revision = revisions.get(root.pk)
        if revision:
            batch = revision.batch
            by_period[batch.entity_id, batch.fee_month].append((root.person_id, root.pk, revision))

    def _pending_entry(person_roots):
        refs = []
        by_entity = {}
        first_wage = None
        for rt in person_roots:
            rv = revisions.get(rt.pk)
            bt = rv.batch if rv else rt.batch
            ref = tax_reference(bt)
            refs.append(ref)
            by_entity[str(bt.entity_id)] = ref
            if first_wage is None and rv and rv.reported_wage is not None:
                first_wage = rv.reported_wage
        return {
            "av": None,
            "by_part": {},
            "tax_by_entity": by_entity,
            "fee_month": None,
            "source_ref": "+".join(refs),
            "reported_wage": first_wage,
            "issue": "整月税单的原件、报税工资、证件或归属依据待核。",
        }

    result = {pid: _pending_entry(proots) for pid, proots in roots_by_person.items()}
    if not revisions:
        return result
    cycle = PayrollAttendanceCycle.objects.filter(
        month=month, status="SEALED", sealed_at__isnull=False
    ).first()
    if not cycle:
        return result
    lineage_ids_by_rev = {}
    all_lineage_ids = set()
    legacy_batches, legacy_people = set(), set()
    for root in roots:
        rev = revisions.get(root.pk)
        if not rev:
            continue
        if rev.lineage is not None:
            lids = _lineage_ids(rev.lineage)
            lineage_ids_by_rev[rev.pk] = lids
            all_lineage_ids.update(lids)
        else:
            legacy_batches.add(rev.batch_id)
            legacy_people.add(root.person_id)
    rows_by_id = (
        {r.pk: r for r in _valid_tax_rows(pk__in=all_lineage_ids)} if all_lineage_ids else {}
    )
    legacy_sources = _claimed_sources(legacy_batches, legacy_people) if legacy_batches else {}
    verified_roots = {}
    for (owner, fee), entries in by_period.items():
        evidence = collect_evidence(
            cycle,
            owner,
            fee,
            lock=False,
            whole_people={pid for pid, _, _ in entries},
            wage_people={pid for pid, _, r in entries if r.reported_wage is not None},
        )
        if evidence.issues:
            continue
        wages = {c.person_id: c.taxable_wage for c in evidence.roster}
        for pid, root_pk, r in entries:
            if r.pk in lineage_ids_by_rev:
                lids = lineage_ids_by_rev[r.pk]
                active = [
                    rows_by_id[i]
                    for i in lids
                    if i in rows_by_id and rows_by_id[i].person_id == pid
                ]
                if not lids or len(active) != len(lids):
                    continue
                if sum(ar.reported_tax for ar in active) != r.personal:
                    continue
                rev_sources = [(ar.file.fingerprint, ar.file.template) for ar in active]
            else:
                rev_sources = legacy_sources.get((r.batch_id, pid), ())
            basis = evidence.whole_bases.get(pid)
            if (
                basis
                and basis.tax_type == r.tax_type
                and basis.document_digest == r.document_digest
                and basis.fingerprint == r.basis_digest
                and (r.reported_wage is None or r.reported_wage == wages.get(pid))
                and current_tax_sources(rev_sources, r.batch, r.tax_type, evidence.config)
            ):
                verified_roots[root_pk] = (owner, fee, r)
    for pid, proots in roots_by_person.items():
        if any(rt.pk not in verified_roots for rt in proots):
            continue
        fees = {verified_roots[rt.pk][1] for rt in proots}
        if len(fees) != 1:
            continue
        only_fee = next(iter(fees))
        by_part = {}
        by_entity = {}
        refs = []
        total_av = None
        for rt in proots:
            owner, _, rev = verified_roots[rt.pk]
            total_av = rev.personal if total_av is None else (total_av + rev.personal)
            part_key = (owner, rev.tax_type)
            by_part[part_key] = (
                by_part[part_key] + rev.personal if part_key in by_part else rev.personal
            )
            ref = tax_reference(rev.batch)
            refs.append(ref)
            by_entity[str(owner)] = ref
        result[pid].update(
            av=total_av,
            by_part=by_part,
            tax_by_entity=by_entity,
            fee_month=month_text(only_fee),
            source_ref="+".join(refs),
            issue=None,
        )
    return result
