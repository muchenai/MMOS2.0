from django.http import HttpResponse
from ninja import File, Form, Router
from ninja.files import UploadedFile

from erp_server.business import ERRORS, PositiveId

from . import services
from .bank_import_schemas import BankImportCancel, BankImportConfirm, BankImportOut, BankImportPage
from .schemas import Limit, Offset

router = Router(tags=["annotation-bank-imports"])


@router.post("bank-imports/preview", response={200: BankImportOut, **ERRORS})
def preview(
    request,
    account_id: Form[PositiveId],
    idempotency_key: Form[str],
    file: File[UploadedFile],
    confirm_account: Form[bool] = False,
):
    return services.bank_import_preview(
        request.auth,
        account_id,
        file,
        idempotency_key=idempotency_key,
        confirm_account=confirm_account,
    )


@router.get("bank-imports", response={200: BankImportPage, **ERRORS})
def batches(request, account_id: PositiveId | None = None, offset: Offset = 0, limit: Limit = 50):
    return services.bank_imports(request.auth, account_id=account_id, offset=offset, limit=limit)


@router.get("bank-imports/{batch_id}", response={200: BankImportOut, **ERRORS})
def detail(request, batch_id: PositiveId):
    return services.bank_import_detail(request.auth, batch_id)


@router.post("bank-imports/{batch_id}/confirm", response={200: BankImportOut, **ERRORS})
def confirm(request, batch_id: PositiveId, payload: BankImportConfirm):
    return services.bank_import_confirm(request.auth, batch_id, payload.model_dump())


@router.post("bank-imports/{batch_id}/cancel", response={200: BankImportOut, **ERRORS})
def cancel(request, batch_id: PositiveId, payload: BankImportCancel):
    return services.bank_import_cancel(request.auth, batch_id, payload.model_dump())


@router.get(
    "bank-imports/{batch_id}/source",
    response={200: bytes, **ERRORS},
    openapi_extra={
        "responses": {
            200: {
                "content": {
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
                }
            }
        }
    },
)
def source(request, response: HttpResponse, batch_id: PositiveId):
    return services.bank_import_source(request.auth, batch_id)
