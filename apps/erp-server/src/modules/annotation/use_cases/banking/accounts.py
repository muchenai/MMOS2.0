"""Serialized, audited bank identity and explicit opening commands."""

import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.organization.services import lock_structure_mutation

from ...bank_schemas import (
    BankAccountInput,
    BankAccountPatch,
    BankAttributionInput,
    BankInput,
    BankOpeningInput,
    BankPatch,
)
from ...models.banking import (
    Bank,
    BankAccount,
    BankAccountOpeningRevision,
    BankOperation,
)
from ...models.cash_journal import CashJournalEntry
from ..finance_projection import finance_read
from ..operations.cash_balance import advance_cash_book, lock_cash_book, today
from ..operations.cash_commands import _validate, command_hash
from .access import access, allowed, bank_read_scope, project, require_bank_action, require_fields


def lock_banking():
    lock_structure_mutation()
    return lock_cash_book()


def replay(actor, data, operation):
    digest = command_hash({"operation": operation, **data})
    row = BankOperation.objects.filter(actor=actor, idempotency_key=data["idempotency_key"]).first()
    if row and row.request_hash != digest:
        raise HttpError(409, "请求标识已用于另一项银行操作")
    return digest, row.result if row else None


def remember(actor, data, digest, result):
    BankOperation.objects.create(
        actor=actor,
        idempotency_key=data["idempotency_key"],
        request_hash=digest,
        result=json.loads(json.dumps(result, cls=DjangoJSONEncoder)),
    )


def audit(actor, action, obj):
    record_business_operation(
        actor=actor,
        action="bank." + action,
        object_type="bank_account",
        object_id=obj.pk,
        after={"version": obj.version},
    )


def page(offset, limit):
    if offset < 0 or not 1 <= limit <= 200:
        raise HttpError(422, "分页范围不合法")


def bank_out(actor, row):
    out = project(
        actor,
        dict(
            id=row.pk,
            bank_name=row.name,
            version=row.version,
            status="ACTIVE" if row.is_active else "DISABLED",
        ),
    )
    out["name"] = out.pop("bank_name", None)
    out["is_active"] = row.is_active if access(actor)["status"]["read"] == "full" else None
    return out


def _company_options(actor):
    holder = access(actor)["holder_name"]
    if not allowed(actor, "manage") or holder["read"] != "full" or not holder["editable"]:
        return []
    from modules.payroll.services import list_enabled_payroll_entities_internal

    return [dict(id=row.pk, name=row.name) for row in list_enabled_payroll_entities_internal()]


def _validate_account_fields(actor, data, row=None):
    require_fields(actor, ("holder_name" if k == "company_id" else k for k in data))
    company_id = data.get("company_id")
    if not row and company_id is None and _company_options(actor):
        raise HttpError(422, "请选择公司主体")
    if company_id is None or (row and company_id == row.company_id):
        return
    if row and row.company_id is not None:
        raise HttpError(409, "已绑定公司主体，不能变更")
    if not any(c["id"] == company_id for c in _company_options(actor)):
        raise HttpError(422, "公司主体不存在或已停用")


def account_out(actor, row):
    result = project(
        actor,
        dict(
            id=row.pk,
            bank_id=row.bank_id,
            bank_name=row.bank.name,
            name=row.name,
            holder_name=row.holder_name,
            branch_name=row.branch_name,
            account_number=row.account_number,
            currency=row.currency,
            status=row.status,
            version=row.version,
            opening_date=row.opening_date,
            opening_amount=format(row.opening_amount, ".2f")
            if row.opening_amount is not None
            else None,
            opening_version=row.opening_version,
        ),
    )
    if access(actor)["holder_name"]["read"] == "full":
        result.update(
            company_id=row.company_id, company_name=row.company.name if row.company_id else None
        )
    result.update(
        can_manage=allowed(actor, "manage"),
        can_open=allowed(actor, "confirm_bank_opening")
        and all(
            access(actor)[k]["editable"]
            for k in ("opening_date", "opening_amount", "reason", "evidence_reference")
        ),
        can_reconcile=allowed(actor, "reconcile")
        and all(
            access(actor)[k]["editable"]
            for k in ("as_of_date", "actual_balance", "reason", "evidence_reference")
        ),
    )
    return result


@bank_read_scope
def banks(actor, *, offset=0, limit=50):
    require_bank_action(actor, "view")
    page(offset, limit)
    rows = Bank.objects.order_by("id")
    return dict(
        items=[bank_out(actor, r) for r in rows[offset : offset + limit]],
        count=rows.count(),
        field_access=access(actor),
    )


@transaction.atomic
def bank_create(actor, data):
    require_bank_action(actor, "manage_banks")
    lock_banking()
    data = _validate(BankInput, data)
    require_fields(actor, ("bank_name", "status"))
    data["name"] = data["name"].strip()
    if not data["name"] or Bank.objects.filter(name=data["name"]).exists():
        raise HttpError(409, "银行名称为空或已存在")
    row = Bank.objects.create(**data)
    audit(actor, "created", row)
    return bank_out(actor, row)


@transaction.atomic
def bank_update(actor, bank_id, data):
    require_bank_action(actor, "manage_banks")
    lock_banking()
    data = _validate(BankPatch, data)
    row = get_object_or_404(Bank.objects.select_for_update(), pk=bank_id)
    if row.version != data.pop("version"):
        raise HttpError(409, "银行已变更，请刷新")
    require_fields(
        actor, ["bank_name" if k == "name" else "status" for k, v in data.items() if v is not None]
    )
    for key, val in data.items():
        if val is not None:
            setattr(row, key, val.strip() if isinstance(val, str) else val)
    if not row.name or Bank.objects.exclude(pk=row.pk).filter(name=row.name).exists():
        raise HttpError(409, "银行名称为空或已存在")
    if not row.is_active and row.accounts.filter(status="ACTIVE").exists():
        raise HttpError(409, "银行仍有启用账户")
    row.version += 1
    row.save()
    audit(actor, "updated", row)
    return bank_out(actor, row)


@bank_read_scope
def bank_accounts(actor, *, bank_id=None, status=None, search="", offset=0, limit=50):
    require_bank_action(actor, "view")
    page(offset, limit)
    rows = BankAccount.objects.select_related("bank", "company").order_by("id")
    if bank_id is not None:
        require_fields(actor, ("bank_id",), action="view")
        rows = rows.filter(bank_id=bank_id)
    if status:
        rows = rows.filter(status=status)
    if search:
        require_fields(actor, ("name", "account_number", "bank_name"), action="view")
        rows = rows.filter(
            Q(name__icontains=search)
            | Q(account_number__icontains=search)
            | Q(bank__name__icontains=search)
        )
    return dict(
        company_options=_company_options(actor),
        items=[account_out(actor, r) for r in rows[offset : offset + limit]],
        count=rows.count(),
        field_access=access(actor),
    )


@bank_read_scope
def bank_account(actor, account_id):
    require_bank_action(actor, "view")
    return account_out(
        actor,
        get_object_or_404(BankAccount.objects.select_related("bank", "company"), pk=account_id),
    )


@transaction.atomic
def bank_account_create(actor, data):
    require_bank_action(actor, "manage")
    lock_banking()
    data = _validate(BankAccountInput, data)
    _validate_account_fields(actor, data)
    data = {k: v.strip() if isinstance(v, str) else v for k, v in data.items()}
    bank = get_object_or_404(Bank, pk=data["bank_id"])
    if not bank.is_active:
        raise HttpError(409, "银行未启用")
    if (
        not data["account_number"]
        or BankAccount.objects.filter(
            bank_id=data["bank_id"], account_number=data["account_number"]
        ).exists()
    ):
        raise HttpError(409, "账号为空或已存在")
    row = BankAccount.objects.create(**data)
    audit(actor, "account_created", row)
    return account_out(actor, row)


@transaction.atomic
def bank_account_update(actor, account_id, data):
    require_bank_action(actor, "manage")
    lock_banking()
    data = _validate(BankAccountPatch, data)
    row = get_object_or_404(
        BankAccount.objects.select_for_update().select_related("bank"), pk=account_id
    )
    if row.version != data.pop("version"):
        raise HttpError(409, "账户已变更，请刷新")
    data = {k: v.strip() if isinstance(v, str) else v for k, v in data.items() if v is not None}
    _validate_account_fields(actor, data, row)
    if row.status == "CLOSED":
        raise HttpError(409, "已关闭账户不能修改")
    if (
        row.cash_entries.exists() or row.opening_version or row.bank_import_batches.exists()
    ) and any(
        k in data and data[k] != getattr(row, k) for k in ("account_number", "currency", "bank_id")
    ):
        raise HttpError(409, "已有业务，不能变更账户身份")
    identity_number = data.get("account_number", row.account_number)
    identity_bank = data.get("bank_id", row.bank_id)
    if (
        not identity_number
        or BankAccount.objects.exclude(pk=row.pk)
        .filter(bank_id=identity_bank, account_number=identity_number)
        .exists()
    ):
        raise HttpError(409, "同一银行账号已存在")
    get_object_or_404(Bank, pk=identity_bank)
    if data.get("status") == "CLOSED":
        from ...models.banking import BankTransferIntent
        from .balances import calculate_account

        value = calculate_account(row)
        imports = getattr(row, "bank_import_batches", None)
        if (
            value["current_balance"] != "0.00"
            or row.cash_entries.filter(inclusion_state="PENDING_REVIEW").exists()
            or BankTransferIntent.objects.filter(status="ACTIVE")
            .filter(Q(entry__bank_account=row) | Q(target_account=row))
            .exists()
            or (
                imports is not None
                and imports.filter(status__in=["PREVIEW", "PREVIEWED", "DRAFT"]).exists()
            )
        ):
            raise HttpError(409, "余额不为零或仍有未处理事项")
    for key, val in data.items():
        setattr(row, key, val)
    if data.get("status") == "ACTIVE" and not Bank.objects.get(pk=row.bank_id).is_active:
        raise HttpError(409, "银行未启用")
    row.version += 1
    row.save()
    audit(actor, "account_updated", row)
    return account_out(actor, row)


@transaction.atomic
def bank_account_opening(actor, account_id, data):
    require_bank_action(actor, "confirm_bank_opening")
    book = lock_banking()
    data = _validate(BankOpeningInput, data)
    require_fields(actor, ("opening_date", "opening_amount", "reason", "evidence_reference"))
    digest, previous = replay(actor, data, f"opening:{account_id}")
    row = get_object_or_404(
        BankAccount.objects.select_for_update().select_related("bank"), pk=account_id
    )
    if previous:
        return account_out(actor, row)
    if row.version != data["version"]:
        raise HttpError(409, "账户已变更，请刷新")
    if (
        data["opening_date"] > today()
        or not data["reason"].strip()
        or not data["evidence_reference"].strip()
    ):
        raise HttpError(422, "期初日期或依据无效")
    if row.status == "CLOSED":
        raise HttpError(409, "账户已关闭")
    if row.opening_date and data["opening_date"] != row.opening_date and row.cash_entries.exists():
        raise HttpError(409, "已有流水，不能改变账户期初日期")
    row.opening_date = data["opening_date"]
    row.opening_amount = data["opening_amount"]
    row.opening_version += 1
    row.version += 1
    row.save()
    BankAccountOpeningRevision.objects.create(
        account=row,
        version=row.opening_version,
        opening_date=row.opening_date,
        opening_amount=row.opening_amount,
        reason=data["reason"],
        evidence_reference=data["evidence_reference"],
        actor=actor,
    )
    audit(actor, "opening_confirmed", row)
    advance_cash_book(book)
    result = account_out(actor, row)
    remember(actor, data, digest, {"account_id": row.pk})
    return result


@bank_read_scope
def bank_opening_history(actor, account_id, *, offset=0, limit=50):
    require_bank_action(actor, "view")
    get_object_or_404(BankAccount, pk=account_id)
    page(offset, limit)
    rows = BankAccountOpeningRevision.objects.filter(account_id=account_id).order_by("-version")
    return dict(
        items=[
            project(
                actor,
                dict(
                    id=r.pk,
                    version=r.version,
                    opening_date=r.opening_date,
                    opening_amount=format(r.opening_amount, ".2f"),
                    reason=r.reason,
                    evidence_reference=r.evidence_reference,
                    created_at=r.created_at,
                ),
            )
            for r in rows[offset : offset + limit]
        ],
        count=rows.count(),
    )


@transaction.atomic
def bank_account_for_cash(
    actor, account_id, business_date, *, inherited_account_id=None, allow_before_opening=False
):
    from datetime import date

    if isinstance(business_date, str):
        business_date = date.fromisoformat(business_date)
    if not account_id:
        raise HttpError(422, "请选择银行账户")
    require_fields(actor, ("bank_id", "name"), action="view")
    from modules.iam.services import require_finance_fields

    require_finance_fields(actor, "cash", ("bank_account_id",), action="edit")
    row = get_object_or_404(
        BankAccount.objects.select_for_update().select_related("bank"), pk=account_id
    )
    if row.status != "ACTIVE" or not row.bank.is_active:
        raise HttpError(409, "资金账户未启用")
    if business_date > today():
        raise HttpError(422, "实际收付日期不能晚于今天")
    if row.opening_date is None or row.opening_amount is None:
        raise HttpError(409, "请先确认账户期初")
    if business_date < row.opening_date and not allow_before_opening:
        raise HttpError(422, "实际收付日期早于账户期初")
    return row


@finance_read("cash", refresh=True)
@transaction.atomic
def assign_cash_bank_account(actor, entry_id, data):
    from ..operations.cash_commands import _revision
    from ..operations.cash_queries import serialize_entry

    require_bank_action(actor, "match")
    from modules.iam.services import require_finance_fields

    from ..operations.cash_queries import _authorize

    _authorize(actor)
    require_finance_fields(actor, "cash", ("bank_account_id",), action="edit")
    require_finance_fields(actor, "cash", ("business_date", "income", "expense"), action="view")
    book = lock_banking()
    data = _validate(BankAttributionInput, data)
    digest, previous = replay(actor, data, f"assign:{entry_id}")
    entry = get_object_or_404(CashJournalEntry.objects.select_for_update(), pk=entry_id)
    if previous:
        return serialize_entry(entry, actor=actor)
    if (
        entry.version != data["version"]
        or entry.status != "ACTIVE"
        or entry.bank_account_id
        or entry.is_opening
    ):
        raise HttpError(409, "流水已变更或已归属账户")
    if entry.legacy_funds_kind != "UNASSIGNED":
        raise HttpError(409, "非银行历史流水，请先核实渠道")
    account = get_object_or_404(BankAccount.objects.select_for_update(), pk=data["account_id"])
    if account.status == "CLOSED":
        raise HttpError(409, "账户已关闭")
    require_fields(actor, ("bank_id", "name"), action="view")
    entry.bank_account = account
    entry.version += 1
    entry.save(update_fields=["bank_account", "version", "updated_at"])
    if not data["reason"].strip():
        raise HttpError(422, "请填写归属原因")
    _revision(entry, actor, "bank_assigned", reason=data["reason"])
    audit(actor, "legacy_assigned", account)
    advance_cash_book(book)
    remember(actor, data, digest, {"entry_id": entry.pk})
    return serialize_entry(entry, actor=actor)


@bank_read_scope
def bank_account_options(actor, *, offset=0, limit=50, include_inactive=False):
    """Cash selectors can inspect mode without inheriting bank management rights."""
    from django.core.exceptions import PermissionDenied

    from ..operations.cash_queries import _authorize

    page(offset, limit)
    permitted = any(
        allowed(actor, code)
        for code in (
            "view",
            "import",
            "post",
            "match",
            "manage",
            "manage_banks",
            "reconcile",
            "transfer",
        )
    )
    if not permitted:
        for write, operation in ((False, None), (True, "create"), (True, "allocate")):
            try:
                _authorize(actor, write=write, operation=operation)
                permitted = True
                break
            except PermissionDenied:
                pass
    if not permitted:
        raise PermissionDenied("无资金账户选择权限")
    rows = BankAccount.objects.select_related("bank", "company").order_by("id")
    if not include_inactive:
        rows = rows.filter(status="ACTIVE", bank__is_active=True)
    items = []
    for row in rows[offset : offset + limit]:
        item = project(
            actor,
            dict(
                id=row.pk,
                bank_id=row.bank_id,
                bank_name=row.bank.name,
                name=row.name,
                account_number=row.account_number,
                currency=row.currency,
                status=row.status,
                version=row.version,
                opening_version=0,
            ),
        )
        if access(actor)["holder_name"]["read"] == "full":
            item.update(
                company_id=row.company_id, company_name=row.company.name if row.company_id else None
            )
        items.append(item)
    return dict(
        items=items,
        count=rows.count(),
        field_access=access(actor),
    )
