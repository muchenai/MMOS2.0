"""人事标准补发表，以专属授权使用，不与财务导入或手录权限互通。"""

from uuid import UUID

from django.http import HttpResponse
from ninja import File, Router
from ninja.files import UploadedFile

from erp_server.business import ERRORS, Error

from . import services
from .schemas_arrears import ArrearsImportOut
from .schemas_monthly_trial import MonthText

router = Router(tags=["payroll"])


@router.get(
    "template",
    response={200: None, **ERRORS},
    openapi_extra={
        "responses": {
            200: {
                "content": {
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {
                        "schema": {"type": "string", "format": "binary"}
                    }
                }
            }
        }
    },
)
def arrears_import_template(request):
    return services.arrears.template(request.auth)


@router.post("import", response={200: ArrearsImportOut, **ERRORS, 503: Error})
def import_salary_arrears(
    request,
    response: HttpResponse,
    month: MonthText,
    idempotency_key: UUID,
    file: File[UploadedFile],
):
    response["Cache-Control"] = "private, no-store"
    return services.arrears.import_file(
        request.auth, month=month, idempotency_key=idempotency_key, upload=file
    )
