from django.http import HttpResponse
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
def commands(request, domain: str | None = None):
    return envelope(request, services.command_manifest(domain=domain))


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
def invoke(request, response: HttpResponse, command_id: str, payload: InvokeInput):
    response["Cache-Control"] = "private, no-store"
    arguments = payload.model_dump()
    if "operation_revision" not in payload.model_fields_set:
        arguments["operation_revision"] = None
    data = services.invoke(request, command_id, **arguments)
    return envelope(request, data, command=command_id)


@router.post(
    "/commands/{command_id}/download",
    auth=cli_bearer,
    response={200: None, **CLI_ERRORS},
)
def download_command(request, command_id: str, payload: InvokeInput):
    revision = (
        payload.operation_revision if "operation_revision" in payload.model_fields_set else None
    )
    return services.download_command(
        request, command_id, payload.params, operation_revision=revision
    )


@router.post(
    "/commands/{command_id}/upload",
    auth=cli_bearer,
    response={200: CliEnvelope[dict], **CLI_ERRORS},
)
def upload_command(
    request,
    response: HttpResponse,
    command_id: str,
    params_json: Form[str],
    idempotency_key: Form[str],
    operation_revision: Form[str],
    file: File[UploadedFile | None] = None,
):
    response["Cache-Control"] = "private, no-store"
    data = services.upload_command(
        request,
        command_id,
        params_json=params_json,
        idempotency_key=idempotency_key,
        operation_revision=operation_revision,
        upload=file,
    )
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
    purpose: Form[str],
    idempotency_key: Form[str],
    operation_revision: Form[str],
    file: File[UploadedFile],
    project_id: Form[PositiveId | None] = None,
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


class PlanInput(StrictSchema):
    command_id: str
    operation_revision: str
    params: dict


class PlanExecuteInput(StrictSchema):
    idempotency_key: str


class PlanConfirmInput(StrictSchema):
    pass


@router.post("/plans", auth=cli_bearer, response={200: CliEnvelope[dict], **CLI_ERRORS})
def create_plan(request, payload: PlanInput):
    return envelope(
        request, services.create_plan(request, **payload.model_dump()), command=payload.command_id
    )


@router.get("/plans/{plan_id}", auth=cli_bearer, response={200: CliEnvelope[dict], **CLI_ERRORS})
def get_plan(request, plan_id: str):
    return envelope(request, services.get_plan(request, plan_id))


@router.get("/plans/{plan_id}/confirmation", response={200: CliEnvelope[dict], **CLI_ERRORS})
def get_plan_confirmation(request, plan_id: str):
    return envelope(request, services.get_plan_confirmation(request, plan_id))


@router.post("/plans/{plan_id}/confirmation", response={200: CliEnvelope[dict], **CLI_ERRORS})
def confirm_plan(request, plan_id: str, payload: PlanConfirmInput):
    return envelope(request, services.confirm_plan(request, plan_id))


@router.post(
    "/plans/{plan_id}/execute", auth=cli_bearer, response={200: CliEnvelope[dict], **CLI_ERRORS}
)
def execute_plan(request, plan_id: str, payload: PlanExecuteInput):
    data = services.execute_plan(request, plan_id, payload.idempotency_key)
    # Command is loaded from the persisted plan, never from caller payload.
    command = services.plan_command(request, plan_id)
    return envelope(
        request, services.scope_effective_actions(data, request.auth.scopes), command=command
    )
