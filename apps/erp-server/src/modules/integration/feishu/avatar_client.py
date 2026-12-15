"""Read work avatars using application credentials only for the contacts API."""

from io import BytesIO
from urllib.parse import urlsplit

import httpx
from django.views.decorators.debug import sensitive_variables
from PIL import Image

from .contact_client import BATCH_USERS_URL, FeishuContactClient, _directory_user
from .oauth_client import TENANT_TOKEN_URL, FeishuError, identifier, object_field

MAX_IMAGE_BYTES = 1024 * 1024


class FeishuAvatarClient(FeishuContactClient):
    @sensitive_variables()
    def avatar_links(self, client, tenant_key, employees):
        app = self.app.require_credentials()
        token = self._json(
            client,
            "POST",
            TENANT_TOKEN_URL,
            json={"app_id": app.app_id, "app_secret": app.app_secret},
        )
        body = self._json(
            client,
            "GET",
            BATCH_USERS_URL,
            headers={"Authorization": f"Bearer {identifier(token, 'tenant_access_token', 4096)}"},
            params={"user_id_type": "open_id", "user_ids": list(employees)},
        )
        items = object_field(body, "data").get("items")
        if not isinstance(items, list):
            raise FeishuError("snapshot_incomplete")
        seen, links = set(), {}
        for row in items:
            user = _directory_user(row)
            account = user["open_id"]
            if account in seen or account not in employees:
                raise FeishuError("identity_conflict")
            seen.add(account)
            if (
                row.get("tenant_key", tenant_key) != tenant_key
                or user["employee_no"] != employees[account]
                or user["status"] != "ACTIVE"
            ):
                continue
            avatar = row.get("avatar")
            if isinstance(avatar, dict) and avatar.get("avatar_240"):
                links[account] = avatar["avatar_240"]
        return links


@sensitive_variables()
def download_avatar(client, link):
    """Only accept bounded raster images from Feishu. Never forward API credentials."""
    try:
        if not isinstance(link, str) or len(link) > 8192 or "\\" in link:
            raise ValueError
        url = urlsplit(link)
        if (
            url.scheme != "https"
            or not (url.hostname or "").endswith((".feishucdn.com", ".feishu.cn"))
            or url.username is not None
            or url.port not in (None, 443)
            or any(ord(c) < 33 or ord(c) == 127 for c in link)
        ):
            raise ValueError
        with client.stream("GET", link, headers={"Accept-Encoding": "identity"}) as response:
            mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if (
                response.status_code != 200
                or mime not in {"image/jpeg", "image/png", "image/webp", "image/gif"}
                or response.headers.get("content-encoding", "identity") != "identity"
            ):
                raise ValueError
            content = bytearray()
            for chunk in response.iter_bytes(chunk_size=65536):
                content.extend(chunk)
                if len(content) > MAX_IMAGE_BYTES:
                    raise ValueError
        with Image.open(BytesIO(content), formats=("PNG", "JPEG", "WEBP", "GIF")) as image:
            if max(image.size) > 1024:
                raise ValueError
            image.thumbnail((240, 240))
            thumbnail = image.convert("RGBA")
            thumbnail.info.clear()
            output = BytesIO()
            thumbnail.save(output, "PNG")
            return output.getvalue()
    except (ValueError, OSError, Image.DecompressionBombError, httpx.HTTPError, httpx.InvalidURL):
        raise FeishuError("invalid_avatar") from None
