"""Persisted, scoped settlement views. No source calls or implicit processing."""

import json

from django.core.exceptions import PermissionDenied
from django.db.models import BooleanField, Func, Q, Value
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.iam.services import part_time_settlement_actor, part_time_settlement_all_allowed
from modules.integration import services as integration

from ..models import (
    CashJournalAllocation,
    CashJournalRevision,
    PartTimeIdentityLink,
    PartTimeSettlementImport,
)
from .part_time_settlement_access import part_time_settlement_records, part_time_settlement_rows
from .part_time_settlement_parser import SHEET


def _search_source_text(search, readable):
    predicate = Q(pk__in=[])
    for key in ("project_name", "project_code", "source_instance_code", "source_approval_code"):
        if readable(key):
            predicate |= Q(**{key + "__icontains": search})
    # Only canonical strings visible in application_out are searchable. Strict paths
    # skip malformed legacy values and the q flag treats user input as literal text.
    literal = json.dumps(search, ensure_ascii=False)
    for path, keys in (
        ("$", ("serial_number", "reason")),
        ("$.payment_details[*]", ("project_name", "project_code", "reason")),
    ):
        conditions = [
            f'(@.{key}.type() == "string" && @.{key} like_regex {literal} flag "iq")'
            for key in keys
            if readable(key)
        ]
        if conditions:
            predicate |= Q(
                Func(
                    "application",
                    Value(f"strict {path} ? ({' || '.join(conditions)})"),
                    Value("{}"),
                    Value(True),
                    function="jsonb_path_exists",
                    output_field=BooleanField(),
                )
            )
    return predicate


def part_time_settlements(
    actor,
    *,
    search="",
    approval_status=None,
    read_status=None,
    payment_status=None,
    attachment_status=None,
    offset=0,
    limit=20,
):
    actor = part_time_settlement_actor(actor)
    _require_module_fields(actor)
    rows = part_time_settlement_records(actor)
    # Field masking also controls search/filter side channels.
    from modules.iam.services import finance_field_access

    finance = integration.part_time_settlement_is_finance(actor)
    fields = (
        finance_field_access(actor, "finance_approval")
        if finance and not part_time_settlement_all_allowed(actor)
        else None
    )

    def readable(key):
        return fields is None or fields[key]["read"] == "full"

    if search.strip():
        rows = rows.filter(_search_source_text(search.strip(), readable))
    for value, field in ((approval_status, "conclusion"), (read_status, "read_status")):
        if value:
            if field != "read_status" and not readable(field):
                raise PermissionDenied
            rows = rows.filter(**{field: value})
    if attachment_status and not readable("attachments"):
        raise PermissionDenied
    if payment_status:
        if not (readable("payment_status") and readable("conclusion")):
            raise PermissionDenied
        rows = rows.filter(conclusion="APPROVED")
    # Derived status filters need all scoped candidates. Ordinary searches only
    # need the current page's cash, cost and attachment projections.
    page = slice(offset, offset + limit)
    rows = rows.order_by("-pk")
    total = None
    if not (payment_status or attachment_status):
        total = rows.count()
        rows = rows[page]
    records = list(rows)
    projected = integration.part_time_source_projection(actor, records)
    attachment_states = _attachment_states(records)
    for item in projected:
        item["attachment_read_status"] = (
            attachment_states.get(item["id"], "PENDING")
            if item["field_access"]["attachments"]["read"] == "full"
            else None
        )
    if attachment_status:
        projected = [
            item for item in projected if item["attachment_read_status"] == attachment_status
        ]
    if payment_status:
        projected = [row for row in projected if row["payment_status"] == payment_status]
    if total is None:
        total = len(projected)
        projected = projected[page]
    return {
        "items": projected,
        "total": total,
        "connection": integration.finance_approval_connection(actor) if finance else None,
        "offset": offset,
        "limit": limit,
    }


def part_time_settlement_detail(actor, record_id):
    actor = part_time_settlement_actor(actor)
    _require_module_fields(actor)
    record = get_object_or_404(part_time_settlement_records(actor), pk=record_id)
    row = integration.part_time_source_projection(actor, [record], include_jobs=True)[0]
    from ..services import part_time_cost_projection

    cost = part_time_cost_projection([record_id])[record_id]
    row["cost_error_code"] = (
        cost["error_code"] if row["field_access"]["cost_status"]["read"] == "full" else None
    )
    attachments = {item["occurrence_key"]: item for item in row["attachments"]}
    original_visible = row["field_access"]["attachments"]["read"] == "full"
    imports = (
        PartTimeSettlementImport.objects.filter(attachment__record_id=record_id).select_related(
            "attachment"
        )
        if original_visible
        else []
    )
    row["attachment_read_status"] = (
        _attachment_states([record]).get(record_id, "PENDING")
        if row["field_access"]["attachments"]["read"] == "full"
        else None
    )
    row["processing"] = [
        {
            "id": batch.pk,
            "occurrence_key": batch.attachment.occurrence_key,
            **_attachment_coordinates(attachments, batch.attachment.occurrence_key),
            "sheet_name": SHEET,
            "archive_status": batch.attachment.state,
            "archive_error_code": batch.attachment.error_code,
            "parse_status": batch.state,
            "parse_error_code": batch.error_code,
            "match_status": batch.match_state,
            "match_error_code": batch.match_error_code,
            "issues": [
                {
                    "row_number": item.get("row_number"),
                    "column": item.get("column"),
                    "code": item.get("code"),
                }
                for item in batch.issues
                if isinstance(item, dict)
            ],
            "detail_total": str(batch.detail_total)
            if batch.detail_total is not None
            and row["field_access"]["approved_amount"]["read"] == "full"
            else None,
        }
        for batch in imports
    ]
    known = {item["occurrence_key"] for item in row["processing"]}
    for archive in (
        record.part_time_archives.exclude(occurrence_key__in=known) if original_visible else []
    ):
        row["processing"].append(
            {
                "id": archive.pk,
                "occurrence_key": archive.occurrence_key,
                **_attachment_coordinates(attachments, archive.occurrence_key),
                "sheet_name": SHEET,
                "archive_status": archive.state,
                "archive_error_code": archive.error_code,
                "parse_status": "PENDING",
                "parse_error_code": "",
                "match_status": "PENDING",
                "match_error_code": "",
                "detail_total": None,
                "issues": [],
            }
        )
    row["processing"].sort(
        key=lambda item: (
            item["attachment_ordinal"] is None,
            item["attachment_ordinal"] or 0,
            item["occurrence_key"],
        )
    )
    from modules.iam.services import finance_field_access

    cash_access = (
        finance_field_access(actor, "cash")
        if integration.part_time_settlement_is_finance(actor)
        and not part_time_settlement_all_allowed(actor)
        else None
    )

    def cash_visible(key):
        return cash_access is None or cash_access[key]["read"] == "full"

    visible = row["field_access"]["paid_amount"]["read"] == "full" and cash_visible(
        "allocation_amount"
    )
    allocations = (
        CashJournalAllocation.objects.filter(finance_approval_id=record_id).select_related(
            "entry__bank_account"
        )
        if visible
        else []
    )
    row["payments"] = [
        {
            "id": str(item.pk),
            "entry_id": item.entry_id,
            "date": item.entry.business_date if cash_visible("business_date") else None,
            "account": item.entry.bank_account.name
            if item.entry.bank_account and cash_visible("account_label")
            else None,
            "summary": item.entry.summary if cash_visible("summary") else None,
            "amount": str(item.amount),
            "active": item.is_active,
            "effective": item.is_active
            and item.entry.status == "ACTIVE"
            and item.entry.inclusion_state == "POSTED"
            and not item.entry.is_opening
            and item.entry.expense > 0,
        }
        for item in allocations
    ]
    row["payment_history"] = []
    entry_ids = {item["entry_id"] for item in row["payments"]}
    for revision in (
        CashJournalRevision.objects.filter(entry_id__in=entry_ids)
        .select_related("actor")
        .order_by("-created_at", "-pk")
    ):
        snapshot = revision.snapshot if isinstance(revision.snapshot, dict) else {}
        for allocation in snapshot.get("allocations", []):
            if (
                not isinstance(allocation, dict)
                or allocation.get("finance_approval_id") != record_id
            ):
                continue
            row["payment_history"].append(
                {
                    "id": f"{revision.pk}:{allocation.get('id', '')}",
                    "entry_id": revision.entry_id,
                    "date": snapshot.get("business_date")
                    if cash_visible("business_date")
                    else None,
                    "account": snapshot.get("account_label")
                    if cash_visible("account_label")
                    else None,
                    "summary": snapshot.get("summary") if cash_visible("summary") else None,
                    "amount": allocation.get("amount"),
                    "actor": revision.actor.get_username()
                    if cash_visible("history_actor")
                    else None,
                    "created_at": revision.created_at,
                    "action": revision.action,
                }
            )
    row["history"] = [
        {
            "id": link.pk,
            "line_id": link.line_id,
            "actor": link.actor.get_username(),
            "created_at": link.created_at,
            "subject_id": link.subject_id,
            "subject_code": link.subject.subject_code,
            "confirmation_available": bool(link.confirmation_ciphertext),
        }
        for link in (
            PartTimeIdentityLink.objects.filter(line__import_batch__attachment__record_id=record_id)
            .select_related("actor", "subject")
            .order_by("-pk")
            if original_visible
            else []
        )
    ]
    return row


def part_time_settlement_lines(
    actor,
    *,
    record_id=None,
    attachment_occurrence=None,
    search="",
    association_status=None,
    offset=0,
    limit=20,
):
    actor = part_time_settlement_actor(actor)
    _require_module_fields(actor)
    from modules.iam.services import finance_field_access

    if (
        integration.part_time_settlement_is_finance(actor)
        and not part_time_settlement_all_allowed(actor)
        and finance_field_access(actor, "finance_approval")["attachments"]["read"] != "full"
    ):
        raise PermissionDenied
    rows = (
        part_time_settlement_rows(actor)
        .filter(amount__isnull=False)
        .select_related("subject", "import_batch__attachment__record")
    )
    if record_id is not None:
        get_object_or_404(part_time_settlement_records(actor), pk=record_id)
        rows = rows.filter(import_batch__attachment__record_id=record_id)
    if attachment_occurrence is not None:
        if record_id is None:
            raise HttpError(422, "请选择审批记录")
        rows = rows.filter(import_batch__attachment__occurrence_key=attachment_occurrence)
    if search.strip():
        rows = rows.filter(
            Q(name__icontains=search.strip()) | Q(subject__subject_code__icontains=search.strip())
        )
    if association_status:
        rows = rows.filter(match_status=association_status)
    total = rows.count()
    ordering = ("row_number", "pk") if record_id is not None else ("-pk",)
    selected = list(rows.order_by(*ordering)[offset : offset + limit])
    records = {
        line.import_batch.attachment.record_id: line.import_batch.attachment.record
        for line in selected
    }
    sources = {
        item["id"]: item
        for item in integration.part_time_source_projection(actor, list(records.values()))
    }
    try:
        part_time_settlement_actor(actor, capability="link_part_time_settlement_person")
        writable_ids = set(
            part_time_settlement_records(actor, write=True)
            .filter(pk__in=records)
            .values_list("pk", flat=True)
        )
    except PermissionDenied:
        writable_ids = set()
    attachments = {
        item["occurrence_key"]: item
        for source in sources.values()
        for item in source["attachments"]
    }
    items = []
    for line in selected:
        record_id = line.import_batch.attachment.record_id
        fields = sources[record_id]["field_access"]
        if fields["attachments"]["read"] != "full":
            raise PermissionDenied
        items.append(
            {
                "id": line.pk,
                "version": line.version,
                "can_link": record_id in writable_ids,
                "record_id": record_id,
                "project_name": sources[record_id].get("project_name"),
                "project_code": sources[record_id].get("project_code"),
                "serial_number": sources[record_id].get("serial_number"),
                "attachment_occurrence": line.import_batch.attachment.occurrence_key,
                **_attachment_coordinates(attachments, line.import_batch.attachment.occurrence_key),
                "name": line.name,
                "identity_mask": line.identity_mask,
                "remark_available": bool(line.remark),
                "amount": str(line.amount) if fields["approved_amount"]["read"] == "full" else None,
                "subject_id": line.subject_id,
                "subject_code": line.subject.subject_code if line.subject_id else None,
                "association_status": line.match_status,
                "sheet_name": line.sheet_name,
                "row_number": line.row_number,
            }
        )
    return {"items": items, "total": total, "offset": offset, "limit": limit}


def _attachment_states(records):
    from modules.integration.models import PartTimeAttachmentArchive

    archives = list(
        PartTimeAttachmentArchive.objects.filter(record_id__in=[row.pk for row in records]).values(
            "id", "record_id", "state"
        )
    )
    batches = {
        item["attachment_id"]: item["state"]
        for item in PartTimeSettlementImport.objects.filter(
            attachment_id__in=[item["id"] for item in archives]
        ).values("attachment_id", "state")
    }
    grouped = {}
    for archive in archives:
        grouped.setdefault(archive["record_id"], []).append(
            batches.get(archive["id"], archive["state"])
        )
    # A frozen, complete manifest remains usable after a partial reread. Older records
    # without a completeness flag keep the existing queue/processing states.
    result = {
        row.pk: "UNAVAILABLE"
        for row in records
        if row.approved_snapshot.get("completeness", {}).get(
            "attachments", row.source_completeness.get("attachments")
        )
        is False
    }
    for record_id, states in grouped.items():
        if all(state == "PARSED" for state in states):
            result[record_id] = "READ"
        elif any(state in {"PARSED", "PARTIAL"} for state in states):
            result[record_id] = "PARTIAL"
        elif any(state in {"FAILED", "EXHAUSTED", "FORMAT_ERROR"} for state in states):
            result[record_id] = "FAILED"
        elif any(state in {"DOWNLOADING", "PARSING"} for state in states):
            result[record_id] = "PROCESSING"
        else:
            result[record_id] = "PENDING"
    return result


def _require_module_fields(actor):
    from modules.iam.services import finance_field_access

    if (
        integration.part_time_settlement_is_finance(actor)
        and not part_time_settlement_all_allowed(actor)
        and finance_field_access(actor, "finance_approval")["approval_type"]["read"] != "full"
    ):
        raise PermissionDenied


def _attachment_coordinates(attachments, occurrence_key):
    attachment = attachments.get(occurrence_key, {})
    return {
        "attachment_name": attachment.get("name"),
        "attachment_ordinal": attachment.get("ordinal"),
    }
