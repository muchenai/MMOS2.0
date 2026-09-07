from django.http import HttpResponseRedirect
from django.middleware.csrf import get_token
from ninja import Router, Schema

from modules.audit.services import record_security_event
from modules.integration.feishu.oauth_client import FeishuError

from .services import LoginRejected, complete_login, end_session, session_info, start_login

router = Router(tags=["iam"])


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
    except (LoginRejected, FeishuError) as exc:
        reason = exc.args[0]
        record_security_event("login_failed", reason, request_id=request.request_id)
        return HttpResponseRedirect(f"/login?error={reason}")


@router.post("logout", response=LoggedOut)
def logout_view(request):
    end_session(request)
    return {"ok": True}
