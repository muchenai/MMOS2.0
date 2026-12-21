"""从封口数据重建扣税前依据，供申报和个税结果核对共用。绝不反读 AV。"""

from decimal import Decimal

from erp_server.cli_helpers import facts_digest

from ..models import PayrollEntity, PayrollPersonIdentity, TaxFilingVersion
from .monthly_adjustments import draft_month
from .monthly_source_releases import source_read_scope


def latest_versions(start, person_ids=None):
    query = TaxFilingVersion.objects.filter(month=start)
    if person_ids is not None:
        query = query.filter(person_id__in=person_ids)
    return {v.person_id: v for v in query.order_by("person_id", "-version").distinct("person_id")}


@source_read_scope()
def income_sources(start, person_ids=None):
    from .monthly_salary_trial import _build_trial_rows, _month_queries

    cycle, versions, people, end = _month_queries(start)
    if not cycle:
        return {}
    if person_ids is not None:
        people = people.filter(pk__in=person_ids)
    records = {}
    ordered = people.order_by("pk")
    for offset in range(0, ordered.count(), 500):
        batch = list(ordered[offset : offset + 500])
        identities = {
            i.person_id: i
            for i in PayrollPersonIdentity.objects.filter(person_id__in=[p.pk for p in batch])
        }
        for item in _build_trial_rows(cycle, versions, batch, start, end, with_deductions=False):
            cols = item["columns"]
            pid = item["person_id"]
            ident = identities.get(pid)
            src = {
                "person_id": pid,
                "name": item["name"],
                "employee_no": item["employee_no"],
                "entity_id": item["entity_id"],
                "tax_type": cols["J"] or "",
                "au": cols["AU"],
                "aq": cols["AQ"] or "0.00",
            }
            digest = facts_digest(
                [
                    start.isoformat(),
                    src,
                    item["profile_versions"],
                    item["source_refs"],
                    ident.id_number_digest if ident else None,
                ]
            )
            records[pid] = {
                **src,
                "source_digest": digest,
                "identity": ident,
                "social_month": item["source_refs"].get("social_fee_month"),
                "social": [cols[c] for c in ("AW", "AX", "AY")],
            }
    return records


def all_parts(version):
    parts = [dict(p, amount=Decimal(p["amount"])) for p in version.parts]
    if version.compensation:
        parts.append(
            {
                "entity_id": version.compensation_entity_id,
                "tax_type": "一次性补偿",
                "project": "",
                "amount": version.compensation,
            }
        )
    return [dict(part, id=str(i)) for i, part in enumerate(parts, 1)]


def is_valid(version, source, active):
    return bool(
        source
        and version.source_digest == source["source_digest"]
        and all(part["entity_id"] in active for part in all_parts(version))
    )


def confirmed_income(month, person_ids=None):
    start = draft_month(month)
    versions = latest_versions(start, person_ids)
    if not versions:
        return {}
    sources = income_sources(start, versions.keys())
    active = set(PayrollEntity.objects.filter(is_enabled=True).values_list("pk", flat=True))
    return {
        pid: {
            "version": v.pk,
            "au": Decimal(sources.get(pid, {}).get("au") or v.taxable),
            "parts": all_parts(v),
            "valid": is_valid(v, sources.get(pid), active),
        }
        for pid, v in versions.items()
    }
