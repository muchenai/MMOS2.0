"""Atomic, explicit statement decisions with preserved evidence and dedup identities."""

import hashlib
import json
import re
import uuid
from collections import Counter, defaultdict
from datetime import time
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.services import (
    finance_authorization,
    finance_field_access,
    mask_finance_value,
    require_finance_fields,
)
from modules.organization.services import lock_structure_mutation

from ... import services
from ...bank_import_schemas import BankImportCancel, BankImportConfirm
from ...models.bank_imports import (
    BankImportBatch,
    BankImportIdentity,
    BankImportOperation,
    BankImportRow,
)
from ...models.banking import BankAccount, BankTransfer
from ...models.cash_journal import CashJournalEntry
from ..banking.balances import missing_duplicate_source
from ..banking.timing import ambiguous_times, booked_times, statement_time
from ..operations.cash_balance import lock_cash_book
from .parsers import MAX_UPLOAD, StatementError, parse_statement

ZERO = Decimal("0.00")
PARSED_PREVIEW_STATES = ("READY", "SUSPECT", "DUPLICATE", "CONFLICT")
EXPIRED_PREVIEW = "旧版预览已失效，请先撤销批次后重新导入"
ROW_FIELDS = {
    "transaction_at": ("cash", "business_date"),
    "income": ("cash", "income"),
    "expense": ("cash", "expense"),
    "bank_balance": ("bank", "current_balance"),
    "counterparty_name": ("cash", "payer"),
    "counterparty_account": ("bank", "account_number"),
    "summary": ("cash", "summary"),
    "bank_reference": ("cash", "transaction_reference"),
    "decision_reason": ("bank", "reason"),
}
MATCH_FIELDS = ("business_date", "income", "expense", "bank_account_id")


def _lock():
    # Match every cash writer's lock order, then account/batch/entry IDs.
    lock_structure_mutation()
    lock_cash_book()


def _hash(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def _key(key):
    if not isinstance(key, str) or not 1 <= len(key.strip()) <= 128:
        raise HttpError(422, "请求标识无效")
    return key.strip()


def _replay(actor, key, digest):
    previous = BankImportOperation.objects.filter(actor=actor, idempotency_key=key).first()
    if previous and previous.request_hash != digest:
        raise HttpError(409, "请求标识已用于其他导入操作")
    return previous


def _remember(actor, key, digest, batch):
    BankImportOperation.objects.create(
        actor=actor, idempotency_key=key, request_hash=digest, batch=batch
    )


def _audit(actor, action, batch):
    record_business_operation(
        actor=actor,
        action="bank_import." + action,
        object_type="bank_import",
        object_id=batch.pk,
        after={"status": batch.status, "version": batch.version},
    )


def _allowed(actor, action):
    try:
        services.require_bank_action(actor, action)
    except PermissionDenied:
        return False
    return True


def _disclosure(actor):
    context = finance_authorization(actor)
    return {
        resource: finance_field_access(actor, resource, context=context)
        for resource in ("cash", "bank")
    }


def _project(value, resource, field, access):
    mode = access[resource][field]["read"]
    return (
        value
        if mode == "full"
        else mask_finance_value(resource, field, value)
        if mode == "masked"
        else None
    )


def _full(access, resource, fields):
    return all(access[resource][field]["read"] == "full" for field in fields)


def _cash_key(row):
    return (timezone.localtime(row.transaction_at).date(), row.income, row.expense)


def _candidate_map(rows, account_id):
    keys = {_cash_key(row) for row in rows if row.transaction_at and row.status != "ERROR"}
    if not keys:
        return {}
    candidates = defaultdict(list)
    entries = CashJournalEntry.objects.filter(
        bank_account_id=account_id,
        business_date__in={key[0] for key in keys},
        income__in={key[1] for key in keys},
        expense__in={key[2] for key in keys},
        status="ACTIVE",
        inclusion_state="POSTED",
        is_opening=False,
    ).exclude(bank_import_rows__status__in=["POSTED", "MATCHED"])
    # Bound ambiguous history as well as uploaded rows; never return an incomplete
    # candidate search as a clean duplicate check.
    for index, entry in enumerate(
        entries.order_by("id").values("id", "business_date", "income", "expense")[:60001]
    ):
        if index == 60000:
            raise HttpError(422, "候选流水过多，请缩小导入日期范围")
        key = (entry["business_date"], entry["income"], entry["expense"])
        if key in keys:
            candidates[key].append(entry["id"])
    return candidates


def _candidates(row, candidates):
    if not row.transaction_at or row.status in {"ERROR", "CONFLICT", "DUPLICATE", "CANCELLED"}:
        return []
    return candidates.get(_cash_key(row), [])[:200]


def _download_allowed(actor, access, *, source_allowed=None):
    return (
        (_allowed(actor, "source") if source_allowed is None else source_allowed)
        and access["bank"]["original_file"]["exportable"]
        and _full(
            access,
            "bank",
            (
                "bank_name",
                "name",
                "holder_name",
                "branch_name",
                "currency",
                "account_number",
                "current_balance",
            ),
        )
        and _full(
            access,
            "cash",
            ("business_date", "payer", "summary", "income", "expense", "transaction_reference"),
        )
    )


def _action_access(actor):
    return {
        action: _allowed(actor, action)
        for action in ("post", "match", "import", "cancel", "source", "confirm_bank_opening")
    }


def _can_compare(access):
    return _full(
        access,
        "bank",
        ("current_balance", "system_balance", "difference", "opening_date", "opening_amount"),
    ) and _full(access, "cash", MATCH_FIELDS)


def _project_balances(account, rows, decisions):
    """Simulate the selected cash effects, replacing matched entries instead of adding them."""
    if account.opening_date is None or account.opening_amount is None:
        return
    events = []
    matched = set()
    for row in rows:
        if row.status not in {"READY", "SUSPECT"} or not row.transaction_at:
            continue
        decision = decisions.get(row.pk) if decisions else None
        if decision and decision["action"] == "SKIP":
            continue
        day = timezone.localtime(row.transaction_at).date()
        if day < account.opening_date:
            continue
        if decision and decision["action"] == "MATCH":
            matched.add(decision["entry_id"])
        events.append(
            (day, statement_time(row.transaction_at, row.has_time), row.income - row.expense, row)
        )
    if not events or not any(row.bank_balance is not None for _, _, _, row in events):
        return
    start, end = min(e[0] for e in events), max(e[0] for e in events)
    posted = CashJournalEntry.objects.filter(
        bank_account=account,
        business_date__gte=account.opening_date,
        is_opening=False,
        status="ACTIVE",
        inclusion_state="POSTED",
    )
    prefix = posted.filter(business_date__lt=start).aggregate(net=Sum(F("income") - F("expense")))[
        "net"
    ]
    running = account.opening_amount + (prefix or ZERO)
    entries = posted.filter(business_date__range=(start, end)).exclude(pk__in=matched)
    times = booked_times(entries)
    events.extend(
        (day, times.get(pk), income - expense, None)
        for pk, day, income, expense in entries.values_list(
            "id", "business_date", "income", "expense"
        )
    )
    ambiguous = ambiguous_times((account.pk, day, clock) for day, clock, _, _ in events)
    for day, clock, net, row in sorted(events, key=lambda event: (event[0], event[1] or time.min)):
        running += net
        if row and row.bank_balance is not None and (account.pk, day, clock) not in ambiguous:
            if abs(running) >= Decimal("10000000000000000"):
                raise HttpError(422, "系统余额超出范围")
            row.system_balance = running


def _has_legacy_rows(rows):
    # 0171 left time precision unset on old rows. A newly parsed date-only
    # transaction has False, while an invalid row can fail before parsing its time.
    return any(row.has_time is None and row.status in PARSED_PREVIEW_STATES for row in rows)


def _serialize(
    actor, batch, *, include_rows=True, access=None, actions=None, decisions=None, candidates=None
):
    access = access if access is not None else _disclosure(actor)
    actions = actions if actions is not None else _action_access(actor)
    rows = list(batch.rows.defer("raw").order_by("row_number")) if include_rows else []
    expired = batch.status == "PREVIEW" and (
        batch.parser_revision != BankImportBatch.PARSER_REVISION
        or (_has_legacy_rows(rows) if include_rows else batch.legacy_count > 0)
    )
    can_review = batch.status == "PREVIEW" and not expired
    if include_rows and can_review and candidates is None and _full(access, "cash", MATCH_FIELDS):
        # A later manual posting or another import may change the decision
        # required for this preview. Do not mutate the captured source rows.
        candidates = _classify_preview(batch, rows)
    compare = _can_compare(access)
    if can_review and rows and compare:
        _project_balances(batch.account, rows, decisions)
    out_rows = []
    for row in rows if include_rows else []:
        value = {
            name: _project(
                format(getattr(row, name), ".2f")
                if name in {"income", "expense", "bank_balance"} and getattr(row, name) is not None
                else getattr(row, name),
                resource,
                field,
                access,
            )
            for name, (resource, field) in ROW_FIELDS.items()
        }
        value.update(
            id=row.pk,
            row_number=row.row_number,
            has_time=statement_time(row.transaction_at, row.has_time) is not None
            if value["transaction_at"]
            else None,
            system_balance=format(row.system_balance, ".2f")
            if compare and row.system_balance is not None
            else None,
            balance_difference=format(row.bank_balance - row.system_balance, ".2f")
            if compare and row.system_balance is not None
            else None,
            status=row.status,
            message=row.message,
            entry_id=row.entry_id,
            candidate_entry_ids=_candidates(row, candidates)
            if candidates and _full(access, "cash", MATCH_FIELDS)
            else [],
        )
        out_rows.append(value)
    post = actions["post"] and all(
        access["cash"][key]["editable"]
        for key in ("business_date", "income", "expense", "payer", "summary")
    )
    match = actions["match"] and _full(access, "cash", MATCH_FIELDS)
    capabilities = dict(
        can_post=post and not expired,
        can_match=match and not expired,
        can_confirm=can_review and (post or match or actions["import"]),
        can_cancel=batch.status != "CANCELLED" and actions["cancel"],
        can_download=_download_allowed(actor, access, source_allowed=actions["source"]),
    )
    field_access = {name: access[resource][field] for name, (resource, field) in ROW_FIELDS.items()}
    field_access.update(
        bank_name=access["bank"]["bank_name"],
        original_name=access["bank"]["original_file"],
        system_balance=access["bank"]["system_balance"],
        balance_difference=access["bank"]["difference"],
    )
    return dict(
        id=batch.pk,
        version=batch.version,
        status=batch.status,
        account_id=batch.account_id,
        opening_confirmed=batch.account.opening_date is not None
        and batch.account.opening_amount is not None,
        can_open=actions["confirm_bank_opening"]
        and all(
            access["bank"][key]["editable"]
            for key in ("opening_date", "opening_amount", "reason", "evidence_reference")
        ),
        bank_name=_project(batch.account.bank.name, "bank", "bank_name", access),
        original_name=_project(batch.original_name, "bank", "original_file", access),
        format=batch.format,
        source_count=len(rows) if include_rows else batch.row_count,
        income=_project(
            format(
                sum((r.income for r in rows), ZERO) if include_rows else batch.total_income or ZERO,
                ".2f",
            ),
            "cash",
            "income",
            access,
        ),
        expense=_project(
            format(
                sum((r.expense for r in rows), ZERO)
                if include_rows
                else batch.total_expense or ZERO,
                ".2f",
            ),
            "cash",
            "expense",
            access,
        ),
        warnings=[*batch.warnings, EXPIRED_PREVIEW] if expired else batch.warnings,
        completeness_pending=batch.completeness_pending
        or (batch.status == "CONFIRMED" and getattr(batch, "missing_duplicate", False)),
        created_at=batch.created_at,
        confirmed_at=batch.confirmed_at,
        cancelled_at=batch.cancelled_at,
        rows=out_rows,
        field_access=field_access,
        capabilities=capabilities,
    )


def _identity_key(batch, row):
    return f"{batch.format}:{row.reliable_reference}" if row.reliable_reference else ""


def _duplicate_context(batch, rows):
    references = defaultdict(set)
    for row in rows:
        if row.reliable_reference and row.status != "ERROR":
            references[_identity_key(batch, row)].add(row.fingerprint)
    identity_rows = list(
        BankImportIdentity.objects.filter(
            account_id=batch.account_id, reference__in=references
        ).values(
            "reference",
            "fingerprint",
            "row__entry__status",
            "row__entry__inclusion_state",
            "row__batch__status",
            "row__batch__file_hash",
            "row__entry_id",
        )
    )
    identities = {identity["reference"]: identity["fingerprint"] for identity in identity_rows}
    booked = {
        identity["reference"]
        for identity in identity_rows
        if identity["row__entry__status"] == "ACTIVE"
        and identity["row__entry__inclusion_state"] == "POSTED"
    }
    retries = {
        identity["reference"]: identity["row__entry_id"]
        for identity in identity_rows
        if identity["row__batch__status"] == "CANCELLED"
        and identity["row__batch__file_hash"] == batch.file_hash
    }
    fingerprints = set(
        BankImportRow.objects.filter(
            batch__account_id=batch.account_id,
            fingerprint__in={row.fingerprint for row in rows if row.fingerprint},
            status__in=["POSTED", "MATCHED", "CANCELLED"],
        )
        .exclude(batch=batch)
        .exclude(batch__status="CANCELLED", batch__file_hash=batch.file_hash)
        .values_list("fingerprint", flat=True)
    )
    return {
        "identities": identities,
        "retries": retries,
        "booked": booked,
        "fingerprints": fingerprints,
        "conflicts": {key for key, values in references.items() if len(values) > 1},
        "candidates": _candidate_map(rows, batch.account_id),
    }


def _classify(batch, row, context, *, seen=None, repeated=False):
    if row.status == "ERROR":
        return "ERROR", row.message
    identity_key = _identity_key(batch, row)
    if identity_key:
        if identity_key in context["conflicts"]:
            return "CONFLICT", "同一银行标识内容冲突"
        previous = context["identities"].get(identity_key)
        if identity_key in context["retries"] and previous == row.fingerprint:
            previous = None
        previous = previous or (seen or {}).get(identity_key)
        if previous:
            return (
                ("DUPLICATE", "银行标识已存在")
                if previous == row.fingerprint
                else ("CONFLICT", "同一银行标识内容冲突")
            )
    if (
        repeated
        or row.fingerprint in context["fingerprints"]
        or (row.transaction_at and _cash_key(row) in context["candidates"])
    ):
        return "SUSPECT", "疑似重复，请核对"
    return "READY", ""


def _classify_preview(batch, rows):
    context = _duplicate_context(batch, rows)
    counts = Counter(row.fingerprint for row in rows if row.status != "ERROR")
    seen = {}
    for row in rows:
        row.status, row.message = _classify(
            batch, row, context, seen=seen, repeated=counts[row.fingerprint] > 1
        )
        identity = _identity_key(batch, row)
        if identity and row.status != "ERROR":
            seen.setdefault(identity, row.fingerprint)
    return context["candidates"]


def bank_import_preview(actor, account_id, uploaded, *, idempotency_key):
    services.require_bank_action(actor, "import")
    key = _key(idempotency_key)
    if not str(uploaded.name).lower().endswith(".xlsx"):
        raise HttpError(422, "仅支持 xlsx 文件")
    source = uploaded.read(MAX_UPLOAD + 1)
    if len(source) > MAX_UPLOAD:
        raise HttpError(422, "xlsx 文件超过大小限制")
    account = get_object_or_404(BankAccount.objects.select_related("bank"), pk=account_id)
    parsed_account_number = account.account_number
    if account.status != "ACTIVE" or not account.bank.is_active:
        raise HttpError(409, "资金账户未启用")
    try:
        statement = parse_statement(source, account_number=account.account_number)
    except StatementError as exc:
        raise HttpError(422, str(exc)) from None
    file_hash = hashlib.sha256(source).hexdigest()
    digest = _hash(
        dict(
            operation="preview",
            account_id=account_id,
            file_hash=file_hash,
            # Preserve the digest shape used by the former default upload command.
            confirm_account=False,
        )
    )
    path = None
    try:
        with transaction.atomic():
            _lock()
            previous = _replay(actor, key, digest)
            if previous:
                return bank_import_detail(actor, previous.batch_id)
            account = get_object_or_404(
                BankAccount.objects.select_for_update().select_related("bank"), pk=account_id
            )
            if account.status != "ACTIVE" or not account.bank.is_active:
                raise HttpError(409, "资金账户未启用")
            if account.account_number != parsed_account_number:
                raise HttpError(409, "资金账户已变更，请重新上传")
            batch = (
                BankImportBatch.objects.filter(account=account, file_hash=file_hash)
                .exclude(status="CANCELLED")
                .first()
            )
            if batch:
                _remember(actor, key, digest, batch)
                return bank_import_detail(actor, batch.pk)
            path = default_storage.save(
                f"bank-statements/{uuid.uuid4().hex}.xlsx", ContentFile(source)
            )
            name = re.split(r"[/\\]", str(uploaded.name))[-1]
            name = re.sub(r"[\x00-\x1f\x7f]", "", name)[:255] or "statement.xlsx"
            batch = BankImportBatch.objects.create(
                account=account,
                file_hash=file_hash,
                source_path=path,
                original_name=name,
                format=statement.format,
                warnings=statement.warnings,
                created_by=actor,
            )
            rows = []
            for parsed in statement.rows:
                row = BankImportRow(
                    batch=batch,
                    row_number=parsed.row_number,
                    raw=parsed.raw,
                    has_time=parsed.has_time,
                    transaction_at=timezone.make_aware(parsed.transaction_at)
                    if parsed.transaction_at
                    else None,
                    income=parsed.income,
                    expense=parsed.expense,
                    bank_balance=parsed.bank_balance,
                    counterparty_name=parsed.counterparty_name[:200],
                    counterparty_account=parsed.counterparty_account[:100],
                    summary=parsed.summary[:1000],
                    bank_reference=parsed.bank_reference[:200],
                    reliable_reference=parsed.reliable_reference[:200],
                    fingerprint=parsed.fingerprint,
                    status="ERROR" if parsed.error else "READY",
                    message=parsed.error,
                )
                rows.append(row)
            candidates = _classify_preview(batch, rows)
            BankImportRow.objects.bulk_create(rows)
            _remember(actor, key, digest, batch)
            _audit(actor, "previewed", batch)
            return _serialize(actor, batch, candidates=candidates)
    except Exception:
        if path:
            default_storage.delete(path)
        raise


def bank_import_detail(actor, batch_id):
    services.require_bank_action(actor, "import")
    return _serialize(
        actor,
        get_object_or_404(
            BankImportBatch.objects.select_related("account__bank").annotate(
                missing_duplicate=missing_duplicate_source()
            ),
            pk=batch_id,
        ),
    )


def bank_imports(actor, *, account_id=None, offset=0, limit=50):
    services.require_bank_action(actor, "import")
    if offset < 0 or not 1 <= limit <= 200:
        raise HttpError(422, "分页范围无效")
    batches = (
        BankImportBatch.objects.select_related("account__bank")
        .annotate(
            missing_duplicate=missing_duplicate_source(),
            row_count=Count("rows"),
            legacy_count=Count(
                "rows",
                filter=Q(rows__has_time__isnull=True, rows__status__in=PARSED_PREVIEW_STATES),
            ),
            total_income=Sum("rows__income"),
            total_expense=Sum("rows__expense"),
        )
        .order_by("-id")
    )
    if account_id:
        batches = batches.filter(account_id=account_id)
    access, actions = _disclosure(actor), _action_access(actor)
    return dict(
        items=[
            _serialize(actor, batch, include_rows=False, access=access, actions=actions)
            for batch in batches[offset : offset + limit]
        ],
        count=batches.count(),
    )


@transaction.atomic
def bank_import_confirm(actor, batch_id, data):
    services.require_bank_action(actor, "import")
    data = validated(BankImportConfirm, data)
    _lock()
    review_only = data.pop("review_only")
    # Keep pre-upgrade command hashes valid when no discrepancy was acknowledged.
    for decision in data["decisions"]:
        if decision["confirmed_system_balance"] is None:
            del decision["confirmed_system_balance"]
    digest = _hash(dict(operation="confirm", batch_id=batch_id, **data))
    previous = None if review_only else _replay(actor, data["idempotency_key"], digest)
    if previous:
        return bank_import_detail(actor, previous.batch_id)
    batch = get_object_or_404(
        BankImportBatch.objects.select_for_update().select_related("account__bank"), pk=batch_id
    )
    if batch.version != data["version"] or batch.status != "PREVIEW":
        raise HttpError(409, "导入批次已变更，请刷新")
    rows = list(batch.rows.select_for_update().order_by("row_number"))
    if batch.parser_revision != BankImportBatch.PARSER_REVISION or _has_legacy_rows(rows):
        raise HttpError(409, EXPIRED_PREVIEW)
    decisions = {item["row_id"]: item for item in data["decisions"]}
    if len(decisions) != len(data["decisions"]) or set(decisions) != {row.pk for row in rows}:
        raise HttpError(422, "请为每一行明确选择处理方式")
    if review_only:
        if any(d["action"] == "MATCH" for d in decisions.values()):
            services.require_bank_action(actor, "match")
            require_finance_fields(actor, "cash", MATCH_FIELDS, action="view")
            candidates = _candidate_map(rows, batch.account_id)
            for row in rows:
                decision = decisions[row.pk]
                if decision["action"] == "MATCH":
                    if decision["entry_id"] not in _candidates(row, candidates):
                        raise HttpError(409, "日记账账户、日期、金额或占用状态不匹配")
                    candidates[_cash_key(row)].remove(decision["entry_id"])
        return _serialize(actor, batch, decisions=decisions)
    _project_balances(batch.account, rows, decisions)
    differences = [
        row
        for row in rows
        if row.system_balance is not None and row.system_balance != row.bank_balance
    ]
    if differences:
        if not _can_compare(_disclosure(actor)):
            raise PermissionDenied("无余额差异核对权限")
        if any(
            decisions[row.pk].get("confirmed_system_balance") != format(row.system_balance, ".2f")
            for row in differences
        ):
            raise HttpError(409, "银行余额与系统余额不一致，请重新核对余额并确认差异")
        batch.warnings.append("银行余额与系统余额存在已确认差异，需核对完整性")
    counts = Counter(row.fingerprint for row in rows if row.status != "ERROR")
    context = _duplicate_context(batch, rows)
    for row in rows:
        decision = decisions[row.pk]
        action, reason = decision["action"], decision["reason"].strip()
        current, _ = _classify(batch, row, context, repeated=counts[row.fingerprint] > 1)
        if action == "SKIP":
            if not reason or decision["entry_id"] is not None:
                raise HttpError(422, "排除行必须填写原因，且不能指定日记账")
            row.status = "SKIPPED"
            # Overlapping exports often repeat an already booked reliable identity.
            # Excluding that evidence creates no gap; voided identities still do.
            if current != "DUPLICATE" or _identity_key(batch, row) not in context["booked"]:
                batch.completeness_pending = True
        else:
            if row.status not in {"READY", "SUSPECT"} or current in {
                "ERROR",
                "CONFLICT",
                "DUPLICATE",
            }:
                raise HttpError(409, "错误、冲突或重复行不能入账，请明确排除")
            services.bank_account_for_cash(
                actor,
                batch.account_id,
                timezone.localtime(row.transaction_at).date(),
                allow_before_opening=True,
            )
            identity = _identity_key(batch, row)
            if (
                identity in context["retries"]
                and identity in context["booked"]
                and (action != "MATCH" or decision["entry_id"] != context["retries"][identity])
            ):
                raise HttpError(409, "原匹配流水仍有效，请重新匹配该笔日记账")
            if action == "POST":
                services.require_bank_action(actor, "post")
                if decision["entry_id"] is not None:
                    raise HttpError(422, "入账行不能指定已有日记账")
                if current == "SUSPECT" and not reason:
                    raise HttpError(422, "疑似重复行入账必须填写核对原因")
                row.entry = services.post_bank_import_entry(
                    actor,
                    account=batch.account,
                    transaction_at=timezone.localtime(row.transaction_at),
                    income=row.income,
                    expense=row.expense,
                    counterparty_name=row.counterparty_name,
                    summary=row.summary,
                    transaction_reference=row.reliable_reference,
                    source_key=f"{batch.pk}:{row.pk}",
                )
                row.status = "POSTED"
            else:
                services.require_bank_action(actor, "match")
                require_finance_fields(actor, "cash", MATCH_FIELDS, action="view")
                if decision["entry_id"] is None:
                    raise HttpError(422, "请选择匹配日记账")
                row.entry = get_object_or_404(
                    CashJournalEntry.objects.select_for_update(), pk=decision["entry_id"]
                )
                if row.entry.pk not in _candidates(row, context["candidates"]):
                    raise HttpError(409, "日记账账户、日期、金额或占用状态不匹配")
                row.status = "MATCHED"
                context["candidates"][_cash_key(row)].remove(row.entry.pk)
            if identity:
                if identity in context["retries"]:
                    BankImportIdentity.objects.filter(
                        account=batch.account, reference=identity
                    ).update(row=row)
                    del context["retries"][identity]
                else:
                    BankImportIdentity.objects.create(
                        account=batch.account,
                        reference=identity,
                        fingerprint=row.fingerprint,
                        row=row,
                    )
                context["identities"][identity] = row.fingerprint
                context["booked"].add(identity)
        row.decision, row.decision_reason = action, reason
        row.save(update_fields=["status", "entry", "decision", "decision_reason", "system_balance"])
    batch.status = "CONFIRMED"
    batch.version += 1
    batch.confirmed_by, batch.confirmed_at = actor, timezone.now()
    batch.completeness_pending = batch.completeness_pending or bool(batch.warnings)
    batch.save()
    _remember(actor, data["idempotency_key"], digest, batch)
    _audit(actor, "confirmed", batch)
    return _serialize(actor, batch)


def _linked_effects(entry):
    from ..banking.transfers import entry_transfer_intent

    return (
        entry.allocations.filter(is_active=True).exists()
        or entry.receipt_projections.exists()
        or entry.returns.filter(status="ACTIVE").exists()
        or entry.original_entry_id
        or entry_transfer_intent(entry)
        or BankTransfer.objects.filter(status="ACTIVE").filter(outgoing_entry=entry).exists()
        or BankTransfer.objects.filter(status="ACTIVE", incoming_entry=entry).exists()
    )


@transaction.atomic
def bank_import_cancel(actor, batch_id, data):
    services.require_bank_action(actor, "cancel")
    data = validated(BankImportCancel, data)
    _lock()
    digest = _hash(dict(operation="cancel", batch_id=batch_id, **data))
    previous = _replay(actor, data["idempotency_key"], digest)
    if previous:
        return _serialize(
            actor,
            get_object_or_404(
                BankImportBatch.objects.select_related("account__bank"), pk=previous.batch_id
            ),
        )
    batch = get_object_or_404(
        BankImportBatch.objects.select_for_update().select_related("account__bank"), pk=batch_id
    )
    if batch.version != data["version"] or batch.status == "CANCELLED":
        raise HttpError(409, "导入批次已变更，请刷新")
    rows = list(batch.rows.select_for_update().order_by("row_number"))
    entries = {
        entry.pk: entry
        for entry in CashJournalEntry.objects.select_for_update()
        .filter(pk__in=[row.entry_id for row in rows if row.entry_id])
        .order_by("id")
    }
    if any(_linked_effects(entry) for entry in entries.values()):
        raise HttpError(409, "批次流水已有业务影响，请先处理关联")
    cancelled_refs = []
    for row in rows:
        if row.status == "POSTED":
            services.cancel_bank_import_entry(actor, entries[row.entry_id])
        if row.status != "SKIPPED":
            if row.reliable_reference:
                cancelled_refs.append(row.reliable_reference)
            row.status = "CANCELLED"
            row.save(update_fields=["status"])
    batch.status = "CANCELLED"
    batch.version += 1
    batch.cancelled_by, batch.cancelled_at, batch.cancel_reason = (
        actor,
        timezone.now(),
        data["reason"],
    )
    batch.save()
    if cancelled_refs:
        # 依赖原已入账银行标识而静默跳过重复行的其他已确认批次，原入账撤销后必须重算完整性。
        still_booked = set(
            BankImportRow.objects.filter(
                batch__account_id=batch.account_id,
                batch__format=batch.format,
                batch__status="CONFIRMED",
                status__in=["POSTED", "MATCHED"],
                reliable_reference__in=cancelled_refs,
                entry__status="ACTIVE",
                entry__inclusion_state="POSTED",
            ).values_list("reliable_reference", flat=True)
        )
        uncovered_refs = [ref for ref in set(cancelled_refs) if ref not in still_booked]
        if uncovered_refs:
            dependent_batch_ids = list(
                BankImportRow.objects.filter(
                    batch__account_id=batch.account_id,
                    batch__format=batch.format,
                    batch__status="CONFIRMED",
                    status="SKIPPED",
                    reliable_reference__in=uncovered_refs,
                )
                .exclude(batch_id=batch.pk)
                .values_list("batch_id", flat=True)
                .distinct()
            )
            if dependent_batch_ids:
                BankImportBatch.objects.filter(pk__in=dependent_batch_ids).update(
                    completeness_pending=True
                )
    _remember(actor, data["idempotency_key"], digest, batch)
    _audit(actor, "cancelled", batch)
    return _serialize(actor, batch)


def bank_import_source(actor, batch_id):
    services.require_bank_action(actor, "source")
    access = _disclosure(actor)
    if not _download_allowed(actor, access):
        raise PermissionDenied("无银行原件访问权限")
    batch = get_object_or_404(BankImportBatch, pk=batch_id)
    try:
        opened = default_storage.open(batch.source_path, "rb")
    except FileNotFoundError:
        raise HttpError(404, "原件暂不可用") from None
    response = FileResponse(
        opened,
        as_attachment=True,
        filename=batch.original_name,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    _audit(actor, "source_downloaded", batch)
    return response
