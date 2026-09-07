from dataclasses import dataclass
from urllib.parse import quote

import httpx
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

AUTHORIZE_URL = "https://accounts.feishu.cn/open-apis/authen/v1/authorize"
TOKEN_URL = "https://open.feishu.cn/open-apis/authen/v2/oauth/token"
USER_INFO_URL = "https://open.feishu.cn/open-apis/authen/v1/user_info"
CONTACT_URL = "https://open.feishu.cn/open-apis/contact/v3/users/"


class FeishuError(Exception):
    """只有稳定错误码可以离开适配层；不得携带上游异常或响应体。"""


@dataclass(frozen=True)
class FeishuProfile:
    tenant_key: str
    open_id: str
    employee_no: str
    union_id: str = ""
    user_id: str = ""


def identifier(data, key, limit=128, *, required=True):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        if required:
            raise FeishuError("identity_incomplete")
        return ""
    return value.strip()


def object_field(data, key):
    value = data.get(key)
    if not isinstance(value, dict):
        raise FeishuError("upstream_invalid")
    return value


class FeishuOAuthClient:
    def __init__(self, transport=None):
        self.transport = transport

    @sensitive_variables()
    def _json(self, client, method, url, **kwargs):
        try:
            response = client.request(method, url, **kwargs)
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError):
            raise FeishuError("feishu_unavailable") from None
        if not isinstance(body, dict) or body.get("code", 0) != 0 or body.get("error"):
            raise FeishuError("feishu_rejected")
        return body

    @sensitive_variables()
    def fetch_profile(self, code, verifier):
        with httpx.Client(timeout=10, follow_redirects=False, transport=self.transport) as client:
            token = self._json(
                client,
                "POST",
                TOKEN_URL,
                json={
                    "grant_type": "authorization_code",
                    "client_id": settings.FEISHU_CLIENT_ID,
                    "client_secret": settings.FEISHU_CLIENT_SECRET,
                    "code": code,
                    "code_verifier": verifier,
                    "redirect_uri": settings.FEISHU_REDIRECT_URI,
                },
            )
            access_token = identifier(token, "access_token", 4096)
            headers = {"Authorization": f"Bearer {access_token}"}
            info = object_field(self._json(client, "GET", USER_INFO_URL, headers=headers), "data")
            tenant = identifier(info, "tenant_key")
            if tenant not in settings.FEISHU_ALLOWED_TENANT_KEYS:
                raise FeishuError("tenant_denied")
            open_id = identifier(info, "open_id")
            # OAuth user_info 不保证带工号；使用同一用户令牌精确查询本人通讯录。
            contact = object_field(
                object_field(
                    self._json(
                        client,
                        "GET",
                        CONTACT_URL + quote(open_id, safe=""),
                        headers=headers,
                        params={"user_id_type": "open_id"},
                    ),
                    "data",
                ),
                "user",
            )
            if identifier(contact, "open_id") != open_id:
                raise FeishuError("identity_conflict")
            status = object_field(contact, "status")
            if status.get("is_activated") is not True or any(
                status.get(key) is not False for key in ("is_exited", "is_resigned", "is_frozen")
            ):
                raise FeishuError("account_inactive")
            return FeishuProfile(
                tenant_key=tenant,
                open_id=open_id,
                employee_no=identifier(contact, "employee_no", 64),
                union_id=identifier(info, "union_id", required=False),
                user_id=identifier(contact, "user_id", required=False),
            )
