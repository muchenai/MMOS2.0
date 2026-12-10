"""Optional read-only cost decomposition from the same weekly calculation inputs."""

from datetime import timedelta
from fractions import Fraction

from ..output_trial_scope import is_trial_work
from .aggregation import number, summed, uses_project_payment
from .cost_basis import cost_basis_projection
from .formulas import FormulaResult

COMPONENTS = ("internal_cost", "external_cost", "external_trial_cost", "subsidy", "extra_cost")


def external_subject_identity(fact):
    subject_id = getattr(fact, "external_subject_id", None)
    if subject_id is None:
        return None, None
    subject = getattr(fact, "external_subject", None)
    code = getattr(subject, "subject_code", None) if subject is not None else None
    return subject_id, code or None


def backfill_external_subject_identities(rows, *, id_key="source_id"):
    missing_ids = {
        row[id_key]
        for row in rows
        if row.get("external_subject_id") is None
        and not (row.get("employee_no") or "").strip()
        and row.get(id_key) is not None
    }
    if not missing_ids:
        return rows
    from modules.annotation.models import ProjectOutputFact

    identities = {
        pk: (subject_id, subject_code or None)
        for pk, subject_id, subject_code in ProjectOutputFact.objects.filter(
            pk__in=missing_ids, external_subject_id__isnull=False
        ).values_list("pk", "external_subject_id", "external_subject__subject_code")
    }
    if not identities:
        return rows
    enriched = []
    for row in rows:
        identity = identities.get(row.get(id_key))
        if (
            identity is not None
            and row.get("external_subject_id") is None
            and not (row.get("employee_no") or "").strip()
        ):
            enriched.append(
                {**row, "external_subject_id": identity[0], "external_subject_code": identity[1]}
            )
        else:
            enriched.append(row)
    return enriched


def archived_cost_detail(report):
    """Recover only operands retained in a pre-cutover publication."""
    result = report.result
    facts = result.get("source_snapshot", {}).get("facts", [])
    versions = {fact[0]: fact[1] for fact in facts}
    published = result.get("calculation_detail", {}).get("rows", [])
    components = {
        key: result["details"][key] for key in COMPONENTS if key in result.get("details", {})
    }
    archive = {"components": components, "daily": [], "rows": []}
    if not published or {row["source_id"] for row in published} != versions.keys():
        return archive, False
    for row in published:
        line = {
            key: row.get(key)
            for key in (
                "employee_no",
                "external_subject_id",
                "external_subject_code",
                "person_name",
                "position_name",
                "source_kind",
                "attendance_hours",
                "hourly_cost",
                "external_rate",
                "output_quantity",
                "cost_pricing_method",
                "cost_quantity_field",
                "cost_quantity",
                "cost_quantity_unit",
                "cost_unit_price",
                "additional_trial_cost",
                "job_id",
            )
        }
        line.update(
            id=row["source_id"],
            work_date=row["date"],
            cost_month=row.get("cost_effective_month"),
            cost_label=None,
            amount=row.get("cost"),
            trial_cost=row.get("cost") if is_trial_work(row.get("work_type")) else None,
            issues=[issue["code"] for issue in row.get("issues", [])],
            source_version=versions[row["source_id"]],
            report_id=report.pk,
            week_start=report.week_start,
        )
        archive["rows"].append(line)
    archive["rows"] = backfill_external_subject_identities(archive["rows"], id_key="id")
    return archive, True


def project_cost_detail(report, source, calculated, metrics, charges):
    from .sources import _decimal, _exact, amount_text, position_cost_lineage

    def metric(item):
        return {
            "value": amount_text(item.value) if not item.issues else None,
            "exact": _exact(item.value) if not item.issues else None,
            "complete": item.value is not None and not item.issues,
            "issues": list(dict.fromkeys(item.issues)),
        }

    components = {key: metric(metrics[key]) for key in COMPONENTS[:3]}
    for key in COMPONENTS[3:]:
        components[key] = metric(number(_decimal(getattr(report, key)), key))
    if source["issues"]:
        components["external_trial_cost"] = metric(FormulaResult(None, source["issues"]))
    daily = []
    shares = {row.day: row for row in charges.days}
    for offset in range(7):
        day = report.week_start + timedelta(days=offset)
        inputs = [row for row in source["inputs"] if row.day == day]
        # No source rows on a day means zero source cost, not incomplete cost.
        # Keep actual source errors and recorded manual charges intact.
        issues = source["issues"]
        if any(row.source_kind not in {"internal", "external"} for row in inputs):
            issues = tuple(dict.fromkeys((*issues, "unknown:source_kind")))
        parts = {}
        for key, kind in (("internal_cost", "internal"), ("external_cost", "external")):
            value = summed(
                calculated.source_costs[row.source_id] for row in inputs if row.source_kind == kind
            )
            parts[key] = metric(FormulaResult(None, issues) if issues else value)
        parts["external_trial_cost"] = metric(FormulaResult(None, issues) if issues else summed([]))
        for key in COMPONENTS[3:]:
            value = getattr(shares[day], key) if day in shares else Fraction(0)
            parts[key] = metric(
                FormulaResult(None, charges.issues) if charges.issues else FormulaResult(value)
            )
        daily.append({"day": day.isoformat(), "components": parts})
    facts = {row.pk: row for row in source["facts"]}
    lines = []
    for row in source["inputs"]:
        fact = facts[row.source_id]
        value = calculated.source_costs[row.source_id]
        issues = tuple(dict.fromkeys(value.issues + row.issues))
        lineage = (
            position_cost_lineage(source, fact, row.role, row.day)
            if row.source_kind == "internal" and row.work_type != "培训"
            else None
        )
        subject_id, subject_code = external_subject_identity(fact)
        lines.append(
            {
                "id": fact.pk,
                "work_date": row.day,
                "employee_no": fact.employee_no,
                "external_subject_id": subject_id,
                "external_subject_code": subject_code,
                "person_name": fact.person_name,
                "position_name": row.role,
                "source_kind": row.source_kind,
                **cost_basis_projection(row),
                "attendance_hours": amount_text(
                    number(row.attendance_hours, "attendance_hours").value
                ),
                "hourly_cost": amount_text(Fraction(row.hourly_cost))
                if row.hourly_cost is not None
                else None,
                "cost_month": str(lineage[0])[:7] if lineage else None,
                "external_rate": amount_text(Fraction(row.external_rate))
                if row.external_rate is not None
                else None,
                "amount": amount_text(value.value)
                if not issues and not uses_project_payment(row)
                else None,
                "trial_cost": amount_text(value.value)
                if is_trial_work(row.work_type) and not uses_project_payment(row)
                else None,
                "source_version": fact.source_version,
                "job_id": fact.last_job_id,
                "report_id": report.pk,
                "week_start": report.week_start,
                "issues": list(issues),
            }
        )
    return {"components": components, "daily": daily, "rows": lines}
