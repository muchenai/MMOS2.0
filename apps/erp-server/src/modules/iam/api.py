from typing import Annotated

from django.http import HttpResponseRedirect
from django.middleware.csrf import get_token
from ninja import Router, Schema
from pydantic import Field

from erp_server.business import ERRORS, PositiveId, StrictSchema

from . import services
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
    display_name: str
    employee_no: str
    permissions: list[str]


class SessionInfo(Schema):
    authenticated: bool
    sso_enabled: bool
    configured: bool
    user: SessionUser | None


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
