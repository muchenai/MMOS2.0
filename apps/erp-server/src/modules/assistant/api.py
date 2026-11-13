from ninja import File, Form, Router, Schema
from ninja.files import UploadedFile

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli import CLI_ERRORS, CliEnvelope, envelope
from modules.iam.types import cli_bearer

from . import services

router = Router(tags=["assistant"])


class AssistantHealthSchema(Schema):
    status: str
    service: str
    actor_id: int


@router.get("/health", response=AssistantHealthSchema)
def health(request):
    """Verify that the session-protected assistant entrypoint is available."""

    return {
        "status": "ok",
        "service": "erp-assistant",
        "actor_id": request.user.pk,
    }


class InvokeInput(StrictSchema):
    params: dict
    operation_revision: str = "1"
    idempotency_key: str | None = None


@router.get("/commands", auth=cli_bearer, response={200: CliEnvelope[dict], **CLI_ERRORS})
def commands(request):
    return envelope(request, services.command_manifest())


@router.get(
    "/commands/{command_id}/schema",
    auth=cli_bearer,
    response={200: CliEnvelope[dict], **CLI_ERRORS},
)
def command_schema(request, command_id: str):
    return envelope(request, services.command_schema(command_id))


@router.post(
    "/commands/{command_id}/invoke",
    auth=cli_bearer,
    response={200: CliEnvelope[dict], **CLI_ERRORS},
)
def invoke(request, command_id: str, payload: InvokeInput):
    arguments = payload.model_dump()
    if "operation_revision" not in payload.model_fields_set:
        arguments["operation_revision"] = None
    data = services.invoke(request, command_id, **arguments)
    return envelope(request, data, command=command_id)


@router.get("/files/{file_id}/download", auth=cli_bearer, response={200: None, **CLI_ERRORS})
def download(request, file_id: PositiveId):
    return services.download(request, file_id)


class ExecutionLookupInput(StrictSchema):
    command_id: str
    idempotency_key: str


@router.post("/executions/lookup", auth=cli_bearer, response={200: CliEnvelope[dict], **CLI_ERRORS})
def lookup_execution(request, payload: ExecutionLookupInput):
    return envelope(request, services.lookup_execution(request, **payload.model_dump()))


@router.post("/files/upload", auth=cli_bearer, response={200: CliEnvelope[dict], **CLI_ERRORS})
def upload_file(
    request,
    project_id: Form[PositiveId],
    purpose: Form[str],
    idempotency_key: Form[str],
    operation_revision: Form[str],
    file: File[UploadedFile],
):
    return envelope(
        request,
        services.upload_file(
            request,
            project_id=project_id,
            purpose=purpose,
            idempotency_key=idempotency_key,
            operation_revision=operation_revision,
            upload=file,
        ),
        command="file.upload",
    )


class UploadLookupInput(StrictSchema):
    idempotency_key: str


@router.post(
    "/files/uploads/lookup", auth=cli_bearer, response={200: CliEnvelope[dict], **CLI_ERRORS}
)
def lookup_upload(request, payload: UploadLookupInput):
    return envelope(
        request, services.lookup_upload(request, payload.idempotency_key), command="file.upload"
    )
