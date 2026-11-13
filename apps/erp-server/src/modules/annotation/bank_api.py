"""Bank HTTP contracts delegate all commands to annotation services."""

from datetime import date

from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .bank_schemas import (
    BankAccountInput,
    BankAccountOut,
    BankAccountPage,
    BankAccountPatch,
    BankActivateInput,
    BankAttributionInput,
    BankBalancesOut,
    BankCancelInput,
    BankInput,
    BankOpeningInput,
    BankOpeningPage,
    BankOut,
    BankPage,
    BankPatch,
    BankReconciliationInput,
    BankReconciliationOut,
    BankReconciliationPage,
    BankTransferInput,
    BankTransferIntentInput,
    BankTransferIntentOut,
    BankTransferOut,
    BankTransferPage,
    LegacyCashChannelInput,
)
from .cash_schemas import CashEntryOut
from .schemas import Limit, Offset

router = Router(tags=["annotation-banking"])


@router.get("banks", response={200: BankPage, **ERRORS})
def banks(request, offset: Offset = 0, limit: Limit = 50):
    return services.banks(request.auth, offset=offset, limit=limit)


@router.post("banks", response={200: BankOut, **ERRORS})
def create_bank(request, payload: BankInput):
    return services.bank_create(request.auth, payload.model_dump())


@router.patch("banks/{bank_id}", response={200: BankOut, **ERRORS})
def update_bank(request, bank_id: PositiveId, payload: BankPatch):
    return services.bank_update(request.auth, bank_id, payload.model_dump(exclude_unset=True))


@router.get("bank-accounts", response={200: BankAccountPage, **ERRORS})
def accounts(
    request,
    bank_id: PositiveId | None = None,
    status: str | None = None,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.bank_accounts(
        request.auth, bank_id=bank_id, status=status, search=search, offset=offset, limit=limit
    )


@router.post("bank-accounts", response={200: BankAccountOut, **ERRORS})
def create_account(request, payload: BankAccountInput):
    return services.bank_account_create(request.auth, payload.model_dump())


@router.get("bank-accounts/{account_id}", response={200: BankAccountOut, **ERRORS})
def account(request, account_id: PositiveId):
    return services.bank_account(request.auth, account_id)


@router.patch("bank-accounts/{account_id}", response={200: BankAccountOut, **ERRORS})
def update_account(request, account_id: PositiveId, payload: BankAccountPatch):
    return services.bank_account_update(
        request.auth, account_id, payload.model_dump(exclude_unset=True)
    )


@router.post("bank-accounts/{account_id}/opening", response={200: BankAccountOut, **ERRORS})
def opening(request, account_id: PositiveId, payload: BankOpeningInput):
    return services.bank_account_opening(request.auth, account_id, payload.model_dump())


@router.get("bank-accounts/{account_id}/opening-history", response={200: BankOpeningPage, **ERRORS})
def opening_history(request, account_id: PositiveId, offset: Offset = 0, limit: Limit = 50):
    return services.bank_opening_history(request.auth, account_id, offset=offset, limit=limit)


@router.get("bank-balances", response={200: BankBalancesOut, **ERRORS})
def balances(request, date_from: date | None = None, date_to: date | None = None):
    return services.bank_balances(request.auth, date_from=date_from, date_to=date_to)


@router.post("bank-balances/activate", deprecated=True, response={200: BankBalancesOut, **ERRORS})
def activate(request, payload: BankActivateInput):
    return services.bank_balances_activate(request.auth, payload.model_dump())


@router.get(
    "bank-accounts/{account_id}/reconciliations", response={200: BankReconciliationPage, **ERRORS}
)
def reconciliations(request, account_id: PositiveId, offset: Offset = 0, limit: Limit = 50):
    return services.bank_reconciliations(request.auth, account_id, offset=offset, limit=limit)


@router.post(
    "bank-accounts/{account_id}/reconciliations", response={200: BankReconciliationOut, **ERRORS}
)
def reconcile(request, account_id: PositiveId, payload: BankReconciliationInput):
    return services.bank_reconcile(request.auth, account_id, payload.model_dump())


@router.post("cash-journal/{entry_id}/bank-account", response={200: CashEntryOut, **ERRORS})
def attribute(request, entry_id: PositiveId, payload: BankAttributionInput):
    return services.assign_cash_bank_account(request.auth, entry_id, payload.model_dump())


@router.get("bank-transfers/candidates", response={200: BankTransferPage, **ERRORS})
def transfer_candidates(
    request, offset: Offset = 0, limit: Limit = 50, entry_id: PositiveId | None = None
):
    return services.bank_transfer_candidates(
        request.auth, entry_id=entry_id, offset=offset, limit=limit
    )


@router.post("bank-transfers", response={200: BankTransferOut, **ERRORS})
def transfer(request, payload: BankTransferInput):
    return services.bank_transfer_create(request.auth, payload.model_dump())


@router.post("bank-transfers/intents", response={200: BankTransferIntentOut, **ERRORS})
def transfer_intent(request, payload: BankTransferIntentInput):
    return services.bank_transfer_intent_create(request.auth, payload.model_dump())


@router.post(
    "bank-transfers/intents/{intent_id}/cancel", response={200: BankTransferIntentOut, **ERRORS}
)
def cancel_transfer_intent(request, intent_id: PositiveId, payload: BankCancelInput):
    return services.bank_transfer_intent_cancel(request.auth, intent_id, payload.model_dump())


@router.post("bank-transfers/{transfer_id}/cancel", response={200: BankTransferOut, **ERRORS})
def cancel_transfer(request, transfer_id: PositiveId, payload: BankCancelInput):
    return services.bank_transfer_cancel(request.auth, transfer_id, payload.model_dump())


@router.get("bank-account-options", response={200: BankAccountPage, **ERRORS})
def account_options(request, offset: Offset = 0, limit: Limit = 50, include_inactive: bool = False):
    return services.bank_account_options(
        request.auth, offset=offset, limit=limit, include_inactive=include_inactive
    )


@router.post("cash-journal/{entry_id}/legacy-channel", response={200: CashEntryOut, **ERRORS})
def legacy_channel(request, entry_id: PositiveId, payload: LegacyCashChannelInput):
    return services.classify_legacy_cash(request.auth, entry_id, payload.model_dump())
