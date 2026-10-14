"""GET-only table adapter, using the existing tenant OAuth transport."""

from urllib.parse import quote

import httpx
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from ..dto.project_tables import ProjectTableSourceError
from .oauth_client import TENANT_TOKEN_URL, FeishuOAuthClient, identifier, object_field


class FeishuTableClient:
    def __init__(self, transport=None):
        self.transport = transport
        self.oauth = FeishuOAuthClient(transport)

    @sensitive_variables()
    def get(self, path, params=None):
        from .oauth_client import FeishuError

        try:
            with httpx.Client(
                timeout=15, follow_redirects=False, transport=self.transport
            ) as client:
                body = self.oauth._json(
                    client,
                    "POST",
                    TENANT_TOKEN_URL,
                    json={
                        "app_id": settings.FEISHU_CLIENT_ID,
                        "app_secret": settings.FEISHU_CLIENT_SECRET,
                    },
                )
                token = identifier(body, "tenant_access_token", 4096)
                body = self.oauth._json(
                    client,
                    "GET",
                    "https://open.feishu.cn/open-apis/" + path,
                    params=params,
                    headers={"Authorization": f"Bearer {token}"},
                )
                return object_field(body, "data")
        except FeishuError as exc:
            code = str(exc)
            if code not in {
                "feishu_unavailable",
                "feishu_rejected",
                "upstream_invalid",
                "identity_incomplete",
            }:
                code = "upstream_invalid"
            raise ProjectTableSourceError(code) from None

    def pages(self, path, params=None):
        params = dict(params or {}, page_size=100)
        result, seen = [], set()
        for _ in range(1000):
            data = self.get(path, params)
            items = data.get("items")
            if not isinstance(items, list):
                raise ProjectTableSourceError("upstream_invalid")
            result.extend(items)
            if data.get("has_more") is False:
                return result
            token = data.get("page_token")
            if not token or token in seen:
                raise ProjectTableSourceError("incomplete_pagination")
            seen.add(token)
            params["page_token"] = token
        raise ProjectTableSourceError("source_too_large")


def segment(value):
    return quote(value, safe="")
