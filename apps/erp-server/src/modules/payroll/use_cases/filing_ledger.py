"""从未扣税试算和人月确认版本投影本月申报清单。每份文件独立核对。"""

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from erp_server.cli_helpers import facts_digest
from modules.hr.models import Person
from modules.iam.services import authorization_read_scope, user_display_names

from ..models import (
    MonthlyPayrollDraft,
    PayrollEntity,
    PayrollSocialPaymentDetail,
    TaxFilingExport,
    TaxFilingVersion,
)
from .close_fund_exclusions import verified_noncontributors
from .filing_access import COMPENSATION, EXPORT, PREPARE, permitted_entities
from .filing_decisions import decision_entities, document, source_errors
from .filing_read import all_parts, income_sources, is_valid, latest_versions
from .filing_templates import DOCUMENT_TYPES, PROJECTS, TEMPLATES, template_digest
from .monthly_adjustments import draft_month
from .payroll_access import require_any_payroll_permission
from .statutory_batches_read import reconciled_fund_payments


def wage_deductions(start, sources, owners):
    """按实缴核对医疗。本月有多张工资表时按缴费主体归属，严禁重复填列。"""
    payments, incomplete = reconciled_fund_payments(start, owners)
    exempt = verified_noncontributors(start, owners)
    social = defaultdict(lambda: defaultdict(lambda: defaultdict(Decimal)))
    for row in PayrollSocialPaymentDetail.objects.filter(
        person_id__in=owners,
        fee_month__in={
            draft_month(sources[i]["social_month"]) for i in owners if sources[i]["social_month"]
        },
        insurance_type__in=["PENSION", "MEDICAL", "LARGE_MEDICAL", "UNEMPLOYMENT"],
        payer_side="PERSONAL",
        id_number_valid=True,
    ).values(
        "person_id",
        "payroll_entity_id",
        "fee_month",
        "insurance_type",
        "payable_amount",
        "id_number_digest",
    ):
        pid = row["person_id"]
        src = sources[pid]
        if (
            src["identity"]
            and row["id_number_digest"] == src["identity"].id_number_digest
            and row["fee_month"].strftime("%Y-%m") == src["social_month"]
        ):
            entity = next(iter(owners[pid])) if len(owners[pid]) == 1 else row["payroll_entity_id"]
            social[pid][entity][row["insurance_type"]] += row["payable_amount"]
    result = {}
    for pid, entities in owners.items():
        pension, combined, unemployment = [
            Decimal(s) if s is not None else None for s in sources[pid]["social"]
        ]
        errors = []
        funds = payments.get(pid, [])
        if pid in incomplete or exempt.get(pid, {}).get("conflict"):
            errors.append("公积金缴存依据待核对")
        if len(entities) > 1 and any(payment.entity_id not in entities for payment in funds):
            errors.append("公积金扣除归属待核对")
        amounts = social[pid]
        if amounts.keys() - entities:
            errors.append("个人社保扣除归属待核对")
        # 多张工资表必须逐项核实扣除归属；仅有一张时沿用已核准的 AW、AY。
        for kinds, expected in [
            (("PENSION",), pension),
            (("MEDICAL", "LARGE_MEDICAL"), combined),
            (("UNEMPLOYMENT",), unemployment),
        ]:
            actual = sum(
                (
                    v[k].quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
                    for v in amounts.values()
                    for k in kinds
                    if k in v
                ),
                Decimal(0),
            )
            if (
                expected is not None
                and (len(entities) > 1 or any(k in v for v in amounts.values() for k in kinds))
                and actual != expected
            ):
                errors.append("个人社保实缴明细与代扣合计不一致")
                break
        for entity in entities:
            detail = amounts.get(entity, {})
            columns = []
            for kind, total in (
                ("PENSION", pension),
                ("MEDICAL", combined),
                ("UNEMPLOYMENT", unemployment),
            ):
                if total is None:
                    columns.append(None)
                elif len(entities) == 1 and (kind != "MEDICAL" or not total):
                    columns.append(total)
                elif kind in detail:
                    columns.append(detail[kind].quantize(Decimal(".01"), rounding=ROUND_HALF_UP))
                else:
                    columns.append(None)
            own = [r for r in funds if len(entities) == 1 or r.entity_id == entity]
            fund = sum((r.personal for r in own), Decimal(0)) if own or pid in exempt else None
            refs = [r.reference for r in own]
            result[pid, entity] = ((*columns, fund), refs, errors)
    return result


@dataclass
class FilingGroup:
    entity_id: int
    tax_type: str
    rows: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    people: set = field(default_factory=set)
    total: Decimal = Decimal(0)

    def add_problem(self, pid, error, *, label=None):
        self.people.add(pid)
        prefix = label or f"人员 #{pid}"
        self.issues.append(f"{prefix}：{error}")

    def digest(self):
        return facts_digest(
            [
                self.entity_id,
                self.tax_type,
                template_digest(self.tax_type),
                [(v.pk, v.source_digest, part, data, refs) for _, v, part, data, refs in self.rows],
            ]
        )

    @sensitive_variables()
    def values(self):
        values = []
        for src, version, part, data, _ in self.rows:
            cells = [
                src["employee_no"],
                src["name"],
                version.document_type,
                document(src["identity"]),
            ]
            amount = part["amount"]
            if self.tax_type == "工资薪金":
                cells.extend([amount, None, *data])
            elif self.tax_type in PROJECTS:
                cells.extend([part["project"], amount])
            else:
                cells.append(amount)
            values.append(cells)
        return values


def collect(start, permitted, *, edit=None, compensate=None):
    sources = income_sources(start)
    versions = latest_versions(start)
    active = set(PayrollEntity.objects.filter(is_enabled=True).values_list("pk", flat=True))
    locked = MonthlyPayrollDraft.objects.filter(
        cycle__month=start, state=MonthlyPayrollDraft.State.LOCKED
    ).exists()
    groups = {}
    items = []
    wages = defaultdict(set)
    for pid, version in versions.items():
        if is_valid(version, sources.get(pid), active):
            for p in version.parts:
                if p["tax_type"] == "工资薪金":
                    wages[pid].add(p["entity_id"])
    deductions = (
        wage_deductions(start, sources, {pid: ids for pid, ids in wages.items() if permitted & ids})
        if wages and any(permitted & ids for ids in wages.values())
        else {}
    )
    missing_pids = sorted(set(versions.keys()) - set(sources.keys()))
    missing_people = (
        {
            p["pk"]: p
            for p in Person.objects.filter(pk__in=missing_pids).values("pk", "name", "employee_no")
        }
        if missing_pids
        else {}
    )

    def _person_label(pid, src):
        if src:
            name = (src.get("name") or "").strip()
            emp_no = (src.get("employee_no") or "").strip()
        else:
            info = missing_people.get(pid) or {}
            name = (info.get("name") or "").strip()
            emp_no = (info.get("employee_no") or "").strip()
        if name and emp_no:
            return f"{name}（{emp_no}）"
        return name or emp_no or f"人员 #{pid}"

    for pid in sorted(sources.keys() | versions.keys()):
        src = sources.get(pid)
        version = versions.get(pid)
        valid = bool(version and is_valid(version, src, active))
        parts = all_parts(version) if version else []
        errors = source_errors(src) if src else ["已不在本月工资范围"]
        if not valid:
            errors.append("申报依据已变更，请重新确认" if version else "申报分项待确认")
            if src and Decimal(src["aq"]) > 0:
                errors.append("赔偿金单报金额待确认")
        if src and edit and src["entity_id"] in edit:
            owners = decision_entities(src, version)
            if owners <= edit:
                needs_auth = Decimal(src["aq"]) > 0 or (
                    version and version.compensation is not None
                )
                items.append(
                    {
                        **{
                            k: src[k]
                            for k in (
                                "person_id",
                                "name",
                                "employee_no",
                                "entity_id",
                                "tax_type",
                                "au",
                                "aq",
                                "source_digest",
                            )
                        },
                        "document_tail": src["identity"].id_number_masked[-4:]
                        if src["identity"]
                        else "",
                        "document_type": version.document_type if version else "",
                        "version": version.version if version else 0,
                        "parts": version.parts if version else [],
                        "compensation": str(version.compensation)
                        if version and version.compensation is not None
                        else None,
                        "compensation_entity_id": version.compensation_entity_id
                        if version
                        else None,
                        "compensation_tax_type": version.compensation_tax_type or None
                        if version
                        else None,
                        "compensation_project": version.compensation_project if version else "",
                        "reason": version.reason if version else "",
                        "issues": errors,
                        "state": "CONFIRMED" if valid else "STALE" if version else "PENDING",
                        "can_edit": not locked and (not needs_auth or owners <= compensate),
                    }
                )
        if errors:
            affected = {(p["entity_id"], p["tax_type"]) for p in parts}
            if src:
                if src["tax_type"] in TEMPLATES:
                    affected.add((src["entity_id"], src["tax_type"]))
                else:
                    affected.update(
                        (src["entity_id"], kind) for kind in TEMPLATES if kind != "一次性补偿"
                    )
                if Decimal(src["aq"]) > 0:
                    affected.add((src["entity_id"], "一次性补偿"))
            person_label = _person_label(pid, src)
            for key in sorted(affected, key=str):
                if key[0] in permitted:
                    groups.setdefault(key, FilingGroup(*key)).add_problem(
                        pid, "、".join(errors), label=person_label
                    )
            continue
        person_label = _person_label(pid, src)
        for part in parts:
            entity = part["entity_id"]
            if entity not in permitted:
                continue
            key = (entity, part["tax_type"])
            group = groups.setdefault(key, FilingGroup(*key))
            group.people.add(pid)
            group.total += part["amount"]
            data, refs = (), []
            if part["tax_type"] == "工资薪金":
                data, refs, problems = deductions[pid, entity]
                for problem in problems:
                    group.add_problem(pid, problem, label=person_label)
            group.rows.append((src, version, part, data, refs))
    for group in groups.values():
        if len(group.rows) > 65535:
            group.issues.append("明细超出 .xls 行数限制")
    return items, groups


def current_group(start, entity_id, tax_type, digest):
    group = collect(start, {entity_id})[1].get((entity_id, tax_type))
    if not group or group.issues or group.digest() != digest:
        raise HttpError(409, "该申报文件的依据已变化或仍有待核对项，请刷新后重新生成")
    return group


@authorization_read_scope
def ledger(actor, month):
    user = require_any_payroll_permission(actor, PREPARE, EXPORT)
    edit = permitted_entities(user, PREPARE)
    download = permitted_entities(user, EXPORT)
    compensate = permitted_entities(user, COMPENSATION)
    permitted = edit | download
    start = draft_month(month)
    entities = [
        {
            "id": e.pk,
            "name": e.name,
            "can_prepare": e.pk in edit and e.is_enabled,
            "can_export": e.pk in download,
            "can_confirm_compensation": e.pk in compensate,
        }
        for e in PayrollEntity.objects.filter(pk__in=permitted).order_by("pk")
    ]
    items, groups = collect(start, permitted, edit=edit, compensate=compensate)
    # 只展示仍有全部主体权限的历史决定。不得通过现有可见分项读出已撤权的历史主体。
    visible = {row["person_id"]: row for row in items if row["version"]}
    for row in items:
        row["history"] = []
    history_versions = list(
        TaxFilingVersion.objects.filter(month=start, person_id__in=visible).order_by("-version")
    )
    confirmer_names = user_display_names({v.confirmed_by_id for v in history_versions})
    for version in history_versions:
        row = visible[version.person_id]
        if version.version > row["version"] or any(
            p["entity_id"] not in edit for p in all_parts(version)
        ):
            continue
        row["history"].append(
            {
                "version": version.version,
                "confirmed_by_id": version.confirmed_by_id,
                "confirmed_by_name": confirmer_names.get(version.confirmed_by_id, ""),
                "confirmed_at": version.confirmed_at,
                "au": str(version.taxable),
                "aq": str(version.compensation_base),
                "compensation": str(version.compensation)
                if version.compensation is not None
                else None,
                "parts": version.parts,
                "reason": version.reason,
                "source_digest": version.source_digest,
            }
        )
    latest = {}
    exported = set()
    for job in (
        TaxFilingExport.objects.filter(month=start, entity_id__in=permitted)
        .order_by("-pk")
        .only("id", "digest", "downloaded_at", "state")
    ):
        if job.downloaded_at:
            exported.add(job.digest)
        if job.digest not in latest or (
            latest[job.digest].state == "FAILED" and job.state == "READY"
        ):
            latest[job.digest] = job
    files = []
    for key, group in sorted(groups.items()):
        digest = group.digest()
        job = latest.get(digest)
        files.append(
            {
                "entity_id": key[0],
                "tax_type": key[1],
                "digest": digest,
                "job_id": job.pk if job and not group.issues else None,
                "state": "PENDING"
                if group.issues
                else "EXPORTED"
                if digest in exported
                else "READY",
                "issues": group.issues,
                "total": format(group.total, ".2f"),
                "people": len(group.people),
            }
        )
    return {
        "month": month,
        "entities": entities,
        "files": files,
        "items": items,
        "projects": PROJECTS,
        "document_types": list(DOCUMENT_TYPES),
    }
