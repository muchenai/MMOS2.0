"""以申报版本和分项认领税单。申报金额与税额分别核验，旧税单和更正链只读。"""

from collections import defaultdict
from decimal import Decimal

from ninja.errors import HttpError

from ..models import PayrollStatutoryFile, PayrollStatutoryRow
from .statutory_batches_config import current_config, month_text
from .statutory_import import filing_match
from .whole_tax import current_tax_sources

ZERO = Decimal("0.00")


def hint_for(row, pid=None):
    return row.filing_hints.get(str(pid or row.person_id), {})


def active_results(versions):
    """工资月锁串行化确认，原行不可更新，更正单只替代指向的那一笔。"""
    out = defaultdict(dict)
    for r in (
        PayrollStatutoryRow.objects.filter(
            filing_version_id__in=versions,
            filing_successor__isnull=True,
            file__batch__status="CONFIRMED",
            file__claimed=True,
            file__issue="",
            issue="",
            reported_tax__isnull=False,
        )
        .select_related("file__batch", "filing_predecessor__file")
        .order_by("pk")
    ):
        out[r.filing_version_id][r.filing_part_id] = r
    return out


def prior_ids(rows):
    return sorted(r.pk for r in rows.values())


def rechecked_files(batch, files, rows, filings):
    """同一份原件仅可在同人、同工资月、同主体的新申报版本上重核。"""
    claimed = {
        f.fingerprint: f
        for f in PayrollStatutoryFile.objects.filter(
            claimed=True,
            fingerprint__in=[f.fingerprint for f in files],
            reverifications__isnull=True,
        )
        .select_related("batch")
        .prefetch_related("rows__filing_successor")
    }
    if batch.corrects_version is not None:
        return set(claimed)
    by_file = defaultdict(list)
    for row in rows:
        by_file[row.file_id].append(row)
    for source in files:
        prev = claimed.get(source.fingerprint)
        if (
            not prev
            or not source.template.startswith("TAX_")
            or source.template != prev.template
            or prev.batch.entity_id != batch.entity_id
            or prev.batch.salary_month != batch.salary_month
            or prev.batch.fee_month != batch.fee_month
            or prev.batch.status != "CONFIRMED"
        ):
            continue
        lines = {line.number: line for line in prev.rows.all()}
        current = by_file[source.pk]
        if not current or len(lines) != len(current):
            continue
        retained = {}
        for row in current:
            old = lines.get(row.number)
            if old is None or not old.person_id or old.reported_tax != row.reported_tax:
                break
            filing = filings.get(old.person_id)
            if row.person_id != old.person_id and not (
                row.issue == "ambiguous_person" and old.person_id in row.selectable_ids
            ):
                break
            version = filing["version"] if filing else None
            previous_version = old.filing_version_id or hint_for(old).get("version")
            if version == previous_version and row.person_id == old.person_id:
                # 多人文件中未改版的人员只保留旧税单，不产生第二笔确认、也不进入本批合计。
                retained[row.pk] = old.filing_hints.get("retained") or old.pk
            elif (
                not filing
                or not filing["valid"]
                or hasattr(old, "filing_successor")
                or version == previous_version
                or hint_for(row, old.person_id).get("version") != version
            ):
                break
        else:
            if len(retained) == len(current):
                continue
            source.reverified_from_id = prev.pk
            for row in current:
                row.file.reverified_from_id = prev.pk
                if row.pk in retained:
                    row.filing_hints["retained"] = retained[row.pk]
                elif row.issue == "ambiguous_person":
                    row.selectable_ids = [lines[row.number].person_id]
            del claimed[source.fingerprint]
    return set(claimed)


def group_errors(batch, group, config, previous, errors):
    """分项唯一性优先于同人多单提示。不同项目可以在同一个结果文件中。"""
    seen = {}
    for row in group:
        hint = hint_for(row)
        part = row.filing_part_id or hint.get("part_id")
        if not part:
            errors.setdefault(row.pk, "filing_unconfirmed")
            continue
        if part in seen:
            errors[seen[part]] = errors[row.pk] = "filing_part_duplicate"
            continue
        seen[part] = row.pk
        old = previous.get(part)
        if old and batch.corrects_version is None:
            errors[row.pk] = "filing_part_duplicate"
            continue
        if batch.corrects_version is not None:
            period = config.periods.get("TAX")
            if not old or old.file.batch.fee_month != batch.fee_month or not period:
                errors[row.pk] = "replaced_tax_source_not_active"
                continue
            if (
                not period.allow_any_source
                and period.tax_replaces.get(row.file.fingerprint) != old.file.fingerprint
            ):
                errors[row.pk] = "correction_replacement_unconfirmed"
                continue
        if any(old.file.batch.fee_month != batch.fee_month for old in previous.values()):
            errors[row.pk] = "fee_month_mapping_unconfirmed"
        elif row.file.reverified_from_id and (
            not row.merge_approved or hint.get("reviewed_file") != row.file.reverified_from_id
        ):
            errors.setdefault(row.pk, "filing_recheck_required")
        elif (
            len(group) + len(previous) - int(old is not None) > 1 or hint.get("compensation")
        ) and (not row.merge_approved or hint.get("reviewed_ids") != prior_ids(previous)):
            errors.setdefault(row.pk, "multiple_tax_slips")


def bind_results(batch, group, candidate, config, previous):
    """财务确认时以最新申报重新核验，并在原件认领前落下不可变的分项关联。"""
    for row in group:
        labor = row.file.template in ("TAX_B2", "TAX_B3")
        error, fresh = filing_match(
            candidate,
            batch.entity_id,
            row.file.template,
            row.income_project if labor else "",
            row.reported_wage,
            config.rules.tax_types.get(row.file.fingerprint),
        )
        hint = hint_for(row)
        if (
            error not in (None, "filing_part_ambiguous")
            or hint.get("version") != fresh.get("version")
            or (
                row.original_issue == "ambiguous_person" and row.person_id not in row.selectable_ids
            )
            or (error is None and hint.get("part_id") != fresh["part_id"])
            or (error and row.filing_part_id not in {part["id"] for part in fresh.get("parts", [])})
        ):
            raise HttpError(409, "申报版本、人员或分项已变化，请重新核对")
        row.filing_version_id = fresh["version"]
        row.filing_part_id = row.filing_part_id or fresh["part_id"]
        row.filing_predecessor = previous.get(row.filing_part_id)


def filed_proofs(month, filings):
    """未到齐的结果可以先确认，不能用申报收入或单张税单代替所有实际代扣。"""
    existing = active_results([f["version"] for f in filings.values()])
    configs = {}
    for pid, filing in filings.items():
        version = filing["version"]
        rows = existing.get(version, {})
        parts = {p["id"]: p for p in filing["parts"]}
        income, by_part, by_entity = (
            defaultdict(Decimal),
            defaultdict(Decimal),
            defaultdict(Decimal),
        )
        valid = filing["valid"] and filing["au"] is not None and bool(parts)
        for part in parts.values():
            income[part["entity_id"], part["tax_type"]] += part["amount"]
        if sum(income.values(), ZERO) != filing["au"]:
            valid = False
        if not rows and valid:
            yield pid, income, None
            continue
        sources, fees = [], set()
        for key, row in rows.items():
            part = parts.get(key)
            batch = row.file.batch
            owner = batch.entity_id
            cfg_key = (owner, batch.fee_month)
            if cfg_key not in configs:
                configs[cfg_key] = current_config(owner, month, batch.fee_month)
            cfg = configs[cfg_key]
            if (
                not part
                or part["entity_id"] != owner
                or pid != row.person_id
                or month != batch.salary_month
                or (row.reported_wage is not None and row.reported_wage != part["amount"])
                or cfg.issues
                or not current_tax_sources(
                    [(row.file.fingerprint, row.file.template)], batch, part["tax_type"], cfg
                )
                or (
                    row.filing_predecessor_id
                    and not cfg.periods["TAX"].allow_any_source
                    and cfg.periods["TAX"].tax_replaces.get(row.file.fingerprint)
                    != row.filing_predecessor.file.fingerprint
                )
            ):
                valid = False
                continue
            fees.add(month_text(batch.fee_month))
            by_part[owner, part["tax_type"]] += row.reported_tax
            by_entity[owner] += row.reported_tax
            sources.append(f"{batch.pk}@{batch.version}:{row.pk}")
        # 补偿可并入对应主体结果表。财务必须明确复核，不能据申报金额推算税额。
        for key, part in parts.items():
            if key in rows:
                continue
            if part["tax_type"] == "一次性补偿" and any(
                r.file.batch.entity_id == part["entity_id"]
                and r.merge_approved
                and hint_for(r).get("decision") == "MERGE_TAX_SLIPS"
                for r in rows.values()
            ):
                by_part[part["entity_id"], part["tax_type"]] = ZERO
            else:
                valid = False
        valid = valid and len(fees) == 1
        yield (
            pid,
            income,
            {
                "source_ref": f"filing:{version}:" + "+".join(sources),
                "fee_month": next(iter(fees)) if len(fees) == 1 else None,
                "expected_au": filing["au"],
                "by_part": dict(by_part),
                "by_entity": dict(by_entity),
                "av": sum(by_part.values(), ZERO) if valid else None,
                "issue": None if valid else "申报分项已失效或税单未核齐，请重新核对。",
            },
        )
