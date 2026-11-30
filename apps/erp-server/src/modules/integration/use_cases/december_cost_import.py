from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal
from re import fullmatch
from zoneinfo import ZoneInfo

from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.hr.models import Person, PersonMonthlyCostLabel
from modules.organization.services import lock_structure_mutation
from modules.payroll import services as payroll

from ..feishu.december_cost_reader import read_cost_source
from ..models import DecemberCostImportBatch, FeishuPersonMapping, FeishuPersonnelSourceSnapshot
from .personnel_source import _mapping_digest

MONTH = date(2026, 12, 1)
CUTOFF = datetime(2026, 12, 7, tzinfo=ZoneInfo("Asia/Shanghai"))


def _issue(row, code):
    return {"record_id": row.get("record_id", ""), "code": code}


def _person_matches(identity, rows, *, lock=False):
    """Check each exact employee number against existing source and account bindings."""
    people = Person.objects.all()
    accounts = FeishuPersonMapping.objects.filter(
        app_id=identity["app_id"],
        tenant__tenant_key=identity["tenant_key"],
    )
    snapshots = FeishuPersonnelSourceSnapshot.objects.filter(
        source="FEISHU_PERSONNEL_MASTER",
        mapping_digest=identity.get("mapping_digest", ""),
        last_success_at__isnull=False,
    ).exclude(mapping_digest="")
    if lock:
        people = people.select_for_update()
        accounts = accounts.select_for_update(of=("self",))
        snapshots = snapshots.select_for_update()
    numbers = dict(
        people.filter(employee_no__in={row.get("employee_no") for row in rows} - {None, ""})
        .order_by("pk")
        .values_list("employee_no", "pk")
    )
    mapped = {
        open_id: (person_id, number)
        for open_id, person_id, number in accounts.filter(
            open_id__in={row.get("open_id") for row in rows} - {None, ""}
        ).values_list("open_id", "person_id", "employee_no_snapshot")
    }
    known = defaultdict(list)
    for record_id, person_id, number in snapshots.filter(
        source_record_id__in=[row.get("record_id") for row in rows]
    ).values_list("source_record_id", "person_id", "employee_no_snapshot"):
        known[record_id].append((person_id, number))
    record_ids = [row["record_id"] for row in rows]
    month_bindings = dict(
        PersonMonthlyCostLabel.objects.filter(month=MONTH)
        .filter(Q(person_id__in=numbers.values()) | Q(source_record_id__in=record_ids))
        .exclude(source_record_id="")
        .values_list("person_id", "source_record_id")
    )
    bound_people = {record: person_id for person_id, record in month_bindings.items()}
    results = []
    for row in rows:
        number = row.get("employee_no")
        person_id = numbers.get(number)
        references = list(known[row["record_id"]])
        if row.get("open_id") in mapped:
            references.append(mapped[row["open_id"]])
        if not number:
            error = "employee_identity_missing"
        elif (
            any(ref != (person_id, number) for ref in references)
            or (person_id in month_bindings and month_bindings[person_id] != row["record_id"])
            or (row["record_id"] in bound_people and bound_people[row["record_id"]] != person_id)
        ):
            error = "employee_identity_conflict"
        elif row.get("expected_person") and row["expected_person"] != person_id:
            error = "employee_identity_changed"
        elif not person_id:
            error = "employee_unmatched"
        else:
            error = ""
        results.append((person_id, error))
    return results


def _evaluate(source, identity, rows, *, freeze=False, lock=False):
    issues, valid = [], []
    labels = set(payroll.december_cost_labels())
    record_counts = Counter(row["record_id"] for row in rows)
    label_counts = Counter(row.get("label") for row in rows)
    matches = _person_matches(identity, rows, lock=lock) if source == "people" else []
    person_counts = Counter(person_id for person_id, _ in matches if person_id)
    for i, row in enumerate(rows):
        record_id, label = row["record_id"], row.get("label")
        error = row.get("error", "")
        if not error and record_counts[record_id] > 1:
            error = "duplicate_source_record"
        if source == "people":
            person_id, mismatch = matches[i]
            if freeze and person_id and not mismatch:
                row["expected_person"] = person_id
            if not error:
                if mismatch:
                    error = mismatch
                elif person_counts[person_id] > 1:
                    error = "employee_ambiguous"
                elif len(row["delivery_line"]) > 128:
                    error = "field_value_invalid"
                elif label and label not in labels:
                    error = "unknown_label"
            if not error:
                valid.append((row, person_id))
        else:
            if not error:
                if label not in labels:
                    error = "unknown_label"
                elif label_counts[label] != 1:
                    error = "duplicate_rate"
                else:
                    raw = row["rate"].strip()
                    if not fullmatch(
                        r"(?:[0-9]{1,10}|[0-9]{1,3}(?:,[0-9]{3}){1,3})(?:\.[0-9]{1,2})?", raw
                    ):
                        error = "invalid_rate"
                    else:
                        amount = Decimal(raw.replace(",", ""))
                        if not 0 < amount < 10**10:
                            error = "invalid_rate"
                        else:
                            valid.append((row, amount))
        if error:
            issues.append(_issue(row, error))
    if source == "rates":
        for label in sorted(labels - set(label_counts)):
            issues.append({"record_id": "", "label": label, "code": "missing_rate"})
    return valid, issues


def capture_december_cost_source(source, *, persist=False):
    if source not in {"people", "rates"}:
        raise ValueError("invalid_cost_source")
    if source == "people" and timezone.now() >= CUTOFF:
        raise ValueError("capture_window_closed")
    identity = {}
    try:
        identity, rows = read_cost_source(source)
        captured = timezone.now()
        if source == "people" and captured >= CUTOFF:
            raise ValueError("capture_window_closed")
        if not rows:
            raise ValueError("cost_source_empty")
    except ValueError as exc:
        if persist:
            failed = DecemberCostImportBatch.objects.create(
                source=source,
                state="READ_FAILED",
                captured_at=timezone.now(),
                source_identity=identity,
                issues=[{"code": str(exc), "record_id": ""}],
            )
            raise ValueError(f"{exc} (batch_id={failed.pk})") from None
        raise
    if source == "people":
        identity = {**identity, "mapping_digest": _mapping_digest()}
    valid, issues = _evaluate(source, identity, rows, freeze=True)
    result = {"rows": len(rows), "valid": len(valid), "issues": len(issues)}
    if persist:
        batch = DecemberCostImportBatch.objects.create(
            source=source,
            source_identity=identity,
            captured_at=captured,
            snapshot=rows,
            issues=issues,
            state="INVALID" if source == "rates" and issues else "CAPTURED",
        )
        result["batch_id"] = batch.pk
    return result


def december_cost_batch_issues(batch_id):
    return _get_batch(batch_id).issues


def _get_batch(batch_id, *, lock=False):
    batches = DecemberCostImportBatch.objects
    try:
        return (batches.select_for_update() if lock else batches).get(pk=batch_id)
    except DecemberCostImportBatch.DoesNotExist:
        raise ValueError("cost_batch_not_found") from None


@transaction.atomic
def apply_december_cost_batch(batch_id):
    from modules.hr import services as hr

    batch = _get_batch(batch_id, lock=True)
    if batch.state == "READ_FAILED":
        raise ValueError("no_frozen_source")
    if batch.state == "INVALID":
        raise ValueError("invalid_rate_batch")
    if batch.state == "APPLIED":
        return {"batch_id": batch.pk, "applied": batch.applied_count, "issues": len(batch.issues)}
    # Both snapshot publication and stale-batch detection must see the same preceding writer.
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(%s, %s)", [2512026, 1 if batch.source == "people" else 2]
        )
    newer = DecemberCostImportBatch.objects.filter(source=batch.source, applied_at__isnull=False)
    if (
        newer.filter(captured_at__gt=batch.captured_at).exists()
        or newer.filter(captured_at=batch.captured_at, pk__gt=batch.pk).exists()
    ):
        raise ValueError("stale_cost_batch")
    if batch.source == "people" and batch.captured_at >= CUTOFF:
        raise ValueError("capture_window_closed")
    if batch.source == "people":
        lock_structure_mutation()
    valid, issues = _evaluate(batch.source, batch.source_identity, batch.snapshot, lock=True)
    previous_errors = {item["record_id"] for item in batch.issues}
    if batch.source == "rates":
        if issues:
            raise ValueError("invalid_rate_batch")
        payroll.publish_december_cost_rates(
            {row["label"]: (amount, row["record_id"]) for row, amount in valid}
        )
    else:
        with hr.monthly_cost_label_import_batch(month=MONTH, batch_id=batch.pk) as apply_row:
            for row, person_id in valid:
                if batch.applied_at and row["record_id"] not in previous_errors:
                    continue
                try:
                    apply_row(
                        person_id=person_id,
                        label=row["label"],
                        delivery_line=row["delivery_line"],
                        source_record_id=row["record_id"],
                    )
                except HttpError as exc:
                    if exc.status_code not in (409, 422):
                        raise
                    issues.append(
                        _issue(
                            row,
                            "employee_identity_conflict"
                            if exc.status_code == 409
                            else "field_value_invalid",
                        )
                    )
    batch.applied_count = len(batch.snapshot) - len(issues)
    batch.state = "PARTIAL" if issues else "APPLIED"
    batch.issues = issues
    batch.applied_at = timezone.now()
    batch.save(update_fields=["state", "applied_count", "issues", "applied_at"])
    return {"batch_id": batch.pk, "applied": batch.applied_count, "issues": len(issues)}
