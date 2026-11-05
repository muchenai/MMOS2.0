from django.http import HttpResponse
from ninja import File, Form, Router, Schema
from ninja.files import UploadedFile

from erp_server.business import ERRORS

from . import services
from .dto.file_preview import FilePreviewInfo

router = Router(tags=["controlled-files"])


class FileOut(Schema):
    file_id: int
    original_name: str
    content_type: str
    size: int
    purpose: str


@router.post("", response={200: FileOut, **ERRORS})
def upload_file(request, project_id: Form[int], purpose: Form[str], file: File[UploadedFile]):
    row = services.upload_file(request.auth, project_id, purpose, file)
    return {
        "file_id": row.pk,
        "original_name": row.original_name,
        "content_type": row.content_type,
        "size": row.size,
        "purpose": row.purpose,
    }


@router.get(
    "/{file_id}/download",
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
def download_file(request, file_id: int):
    return services.download_file(request.auth, file_id)


@router.get(
    "/{file_id}/preview",
    response=ERRORS,
    openapi_extra={
        "responses": {
            200: {
                "content": {
                    content_type: {"schema": {"type": "string", "format": "binary"}}
                    for content_type in ("image/png", "image/jpeg", "image/webp", "application/pdf")
                }
            }
        }
    },
)
def preview_file(request, file_id: int):
    return services.download_file(request.auth, file_id, preview=True)


@router.get("/{file_id}/info", response={200: FilePreviewInfo, **ERRORS})
def file_info(request, response: HttpResponse, file_id: int):
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return services.file_info(request.auth, file_id)
