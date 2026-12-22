from typing import Annotated

from django.http import FileResponse, HttpResponseRedirect
from django.middleware.csrf import get_token
from ninja import Router, Schema
from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import ERRORS, PositiveId, StrictSchema

from . import services
from .authorization_schemas import (
    AuthorizationBatchChange,
    AuthorizationBatchSave,
    AuthorizationBatchSaved,
    AuthorizationChange,
    AuthorizationDelete,
    AuthorizationDeleteSave,
    AuthorizationEventPage,
    AuthorizationExplanation,
    AuthorizationLegacyPage,
    AuthorizationPersonOption,
    AuthorizationPreview,
    AuthorizationSave,
    AuthorizationSaved,
    AuthorizationState,
)
from .cli_api import router as cli_router
from .diagnosis_schemas import (
    DiagnosisObjectType,
    PermissionDiagnosisInput,
    PermissionDiagnosisOptions,
    PermissionDiagnosisOut,
)
from .services import (
    LOGIN_FAILURES,
    LoginRejected,
    complete_login,
    end_session,
    record_login_failure,
    session_info,
    start_login,
)

router = Router(tags=["iam"])


@router.post(
    "authorization/diagnosis",
    response={200: PermissionDiagnosisOut, **ERRORS},
    operation_id="permission_diagnosis",
)
def permission_diagnosis(request, payload: PermissionDiagnosisInput):
    return services.permission_diagnosis(request.auth, payload.model_dump())


@router.get(
    "authorization/diagnosis/options",
    response={200: PermissionDiagnosisOptions, **ERRORS},
    operation_id="permission_diagnosis_options",
)
def permission_diagnosis_options(
    request,
    object_type: DiagnosisObjectType,
    search: Annotated[str, Field(max_length=200)] = "",
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=50)] = 20,
):
    return services.permission_diagnosis_options(
        request.auth, object_type=object_type, search=search, offset=offset, limit=limit
    )


class PersonLinkInput(StrictSchema):
    user_id: PositiveId
    person_id: PositiveId


class UserOption(Schema):
    user_id: int
    employee_no: str
    display_name: str
    person_id: int | None


class UserOptions(Schema):
    count: int
    items: list[UserOption]


class PersonLinkOption(Schema):
    id: int
    label: str


class PersonLinkOptions(Schema):
    count: int
    items: list[PersonLinkOption]


@router.get("person-link-options", response={200: PersonLinkOptions, **ERRORS})
def get_person_link_options(
    request,
    search: str = "",
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=100)] = 50,
):
    return services.person_link_options(request.auth, search=search, offset=offset, limit=limit)


@router.post("person-links", response={200: PersonLinkInput, **ERRORS})
def create_person_link(request, payload: PersonLinkInput):
    return services.link_person(request.auth, **payload.model_dump())


@router.get("user-options", response={200: UserOptions, **ERRORS})
def get_user_options(
    request,
    search: str = "",
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=100)] = 50,
):
    return services.user_options(request.auth, search=search, offset=offset, limit=limit)


class SessionUser(Schema):
    id: int
    avatar_url: str | None = None
    avatar_refresh_pending: bool = Field(default_factory=bool)
    display_name: str
    employee_no: str
    permissions: list[str]


class SessionInfo(Schema):
    authenticated: bool
    sso_enabled: bool
    configured: bool
    user: SessionUser | None


@router.get(
    "avatar/{version}",
    response={200: None, **ERRORS},
    operation_id="readAvatar",
    openapi_extra={
        "responses": {
            200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}}
        }
    },
)
def read_avatar(
    request,
    version: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")],
    person_id: PositiveId | None = None,
):
    image = services.avatar_file(
        request.auth, request.session["iam_identity_id"], version=version, person_id=person_id
    )
    response = FileResponse(image, content_type="image/png")
    response["Cache-Control"] = "private, no-cache"
    response["X-Content-Type-Options"] = "nosniff"
    return response


class LoggedOut(Schema):
    ok: bool


@router.get("session", auth=None, response=SessionInfo)
def session(request):
    result = session_info(request)
    get_token(request)
    return result


@router.get("feishu/login", auth=None)
def feishu_login(request, return_to: str = "/"):
    try:
        return HttpResponseRedirect(start_login(request, return_to))
    except LoginRejected as exc:
        return HttpResponseRedirect(f"/login?error={exc.args[0]}")


@router.get("feishu/callback", auth=None)
def feishu_callback(request, state: str = "", code: str = "", error: str = ""):
    if services.is_training_checkout_callback(request, state):
        try:
            return HttpResponseRedirect(
                services.complete_training_checkout_oauth(
                    request, state=state, code=code, error=error
                )
            )
        except HttpError:
            return HttpResponseRedirect("/training-checkout?error=authorization_failed")
    try:
        return HttpResponseRedirect(complete_login(request, state=state, code=code, error=error))
    except LOGIN_FAILURES as exc:
        reason = exc.args[0]
        record_login_failure(reason, request_id=request.request_id)
        return HttpResponseRedirect(f"/login?error={reason}")


@router.post("logout", response=LoggedOut)
def logout_view(request):
    end_session(request)
    return {"ok": True}


@router.get(
    "authorization/state",
    response={200: AuthorizationState, **ERRORS},
    operation_id="authorization_state",
)
def authorization_state(
    request,
    include_legacy: bool = True,
    include_events: bool = True,
):
    return services.authorization_state(
        request.auth,
        include_legacy=include_legacy,
        include_events=include_events,
    )


@router.post(
    "authorization/preview",
    response={200: AuthorizationPreview, **ERRORS},
    operation_id="authorization_preview",
)
def authorization_preview(request, payload: AuthorizationChange):
    return services.authorization_preview(request.auth, payload.model_dump())


@router.post(
    "authorization/save",
    response={200: AuthorizationSaved, **ERRORS},
    operation_id="authorization_save",
)
def authorization_save(request, payload: AuthorizationSave):
    return services.authorization_save(request.auth, payload.model_dump())


@router.post(
    "authorization/batch-preview",
    response={200: AuthorizationPreview, **ERRORS},
    operation_id="authorization_batch_preview",
)
def authorization_batch_preview(request, payload: AuthorizationBatchChange):
    return services.authorization_batch_preview(request.auth, payload.model_dump())


@router.post(
    "authorization/batch-save",
    response={200: AuthorizationBatchSaved, **ERRORS},
    operation_id="authorization_batch_save",
)
def authorization_batch_save(request, payload: AuthorizationBatchSave):
    return services.authorization_batch_save(request.auth, payload.model_dump())


@router.post(
    "authorization/delete-preview",
    response={200: AuthorizationPreview, **ERRORS},
    operation_id="authorization_delete_preview",
)
def authorization_delete_preview(request, payload: AuthorizationDelete):
    return services.authorization_delete_preview(request.auth, payload.model_dump())


@router.post(
    "authorization/delete",
    response={200: AuthorizationSaved, **ERRORS},
    operation_id="authorization_delete",
)
def authorization_delete(request, payload: AuthorizationDeleteSave):
    return services.authorization_delete(request.auth, payload.model_dump())


@router.get(
    "authorization/archives",
    response={200: AuthorizationEventPage, **ERRORS},
    operation_id="authorization_archives",
)
def authorization_archives(
    request,
    search: str = "",
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=100)] = 50,
):
    return services.authorization_archives(request.auth, search, offset, limit)


@router.get(
    "authorization/people/{person_id}",
    response={200: AuthorizationExplanation, **ERRORS},
    operation_id="authorization_explain",
)
def authorization_explain(request, person_id: int):
    return services.authorization_explain(request.auth, person_id)


@router.get(
    "authorization/people-options",
    response={200: list[AuthorizationPersonOption], **ERRORS},
    operation_id="authorization_people_options",
)
def authorization_people_options(
    request,
    search: str = "",
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=100)] = 50,
):
    return services.authorization_people_options(request.auth, search, offset, limit)


@router.get(
    "authorization/legacy",
    response={200: AuthorizationLegacyPage, **ERRORS},
    operation_id="authorization_legacy",
)
def authorization_legacy(
    request,
    search: str = "",
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=100)] = 50,
):
    return services.authorization_legacy(request.auth, search, offset, limit)


@router.get(
    "authorization/events",
    response={200: AuthorizationEventPage, **ERRORS},
    operation_id="authorization_events",
)
def authorization_events(
    request,
    search: str = "",
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=100)] = 50,
    role_id: PositiveId | None = None,
):
    return services.authorization_events(request.auth, search, offset, limit, role_id=role_id)


router.add_router("cli", cli_router)
