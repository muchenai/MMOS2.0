"""按业务域隔离机器人凭据；上层须先完成权限、范围、审计和持久化幂等校验。"""

import hashlib
import json
import re

import httpx
from django.views.decorators.debug import sensitive_variables

from .apps import business_app
from .oauth_client import TENANT_TOKEN_URL, FeishuError

MESSAGE_URL = "https://open.feishu.cn/open-apis/im/v1/messages"
FILE_UPLOAD_URL = "https://open.feishu.cn/open-apis/im/v1/files"
MAX_BOT_FILE_BYTES = 30 * 1024 * 1024
_ALLOWED_UPLOAD_TYPES = frozenset({"pdf", "opus", "mp4", "doc", "xls", "ppt", "stream"})


class MessageDeliveryUnconfirmed(FeishuError):
    """The message request may have succeeded without a usable receipt."""


class FeishuBotClient:
    def __init__(self, domain, transport=None):
        self.app = business_app(domain).require_credentials()
        self.transport = transport

    @sensitive_variables()
    def _json(
        self,
        client,
        url,
        *,
        unavailable_code="bot_send_unavailable",
        rejected_code="bot_send_rejected",
        **kwargs,
    ):
        response_error = MessageDeliveryUnconfirmed if url == MESSAGE_URL else FeishuError
        try:
            response = client.post(url, **kwargs)
        except httpx.HTTPError:
            raise response_error(unavailable_code) from None
        if response.status_code >= 500 or response.status_code == 429:
            raise response_error(unavailable_code)
        try:
            body = response.json()
        except ValueError:
            raise response_error("bot_response_invalid") from None
        if not isinstance(body, dict) or type(body.get("code")) is not int:
            raise response_error("bot_response_invalid")
        if body["code"] != 0:
            raise FeishuError(rejected_code)
        if response.status_code != 200:
            raise response_error("bot_response_invalid")
        return body

    @sensitive_variables()
    def _fetch_token(self, client) -> str:
        token = self._json(
            client,
            TENANT_TOKEN_URL,
            json={
                "app_id": self.app.app_id,
                "app_secret": self.app.app_secret,
            },
        ).get("tenant_access_token")
        if not isinstance(token, str) or not token or len(token) > 4096:
            raise FeishuError("bot_response_invalid")
        return token

    @sensitive_variables()
    def send_text(
        self,
        user_id,
        text,
        *,
        message_key,
        receive_id_type="user_id",
        allow_open_id=False,
    ):
        return self._send(
            user_id,
            text,
            message_key=message_key,
            receive_id_type=receive_id_type,
            allow_open_id=allow_open_id,
        )

    @sensitive_variables()
    def send_card(self, user_id, card, *, message_key):
        if not isinstance(card, dict):
            raise FeishuError("bot_content_invalid")
        return self._send(
            user_id, json.dumps(card, ensure_ascii=False), message_key=message_key, card=True
        )

    @sensitive_variables()
    def upload_file(self, file_bytes: bytes, file_name: str, *, file_type: str = "pdf") -> str:
        """上传证明 PDF 等文件至飞书 IM 文件存储，返回 file_key。"""
        if not isinstance(file_bytes, (bytes, bytearray)) or not file_bytes:
            raise FeishuError("bot_file_invalid")
        if len(file_bytes) > MAX_BOT_FILE_BYTES:
            raise FeishuError("bot_file_too_large")
        clean_name = str(file_name or "").strip()
        if not clean_name or len(clean_name) > 255 or "/" in clean_name or "\\" in clean_name:
            raise FeishuError("bot_file_name_invalid")
        clean_type = str(file_type or "pdf").strip().lower()
        if clean_type not in _ALLOWED_UPLOAD_TYPES:
            raise FeishuError("bot_file_type_invalid")
        mime = "application/pdf" if clean_type == "pdf" else "application/octet-stream"
        with httpx.Client(timeout=20, follow_redirects=False, transport=self.transport) as client:
            token = self._fetch_token(client)
            data = self._json(
                client,
                FILE_UPLOAD_URL,
                unavailable_code="bot_file_upload_unavailable",
                rejected_code="bot_file_upload_rejected",
                headers={"Authorization": f"Bearer {token}"},
                data={"file_type": clean_type, "file_name": clean_name},
                files={"file": (clean_name, bytes(file_bytes), mime)},
            ).get("data")
        file_key = data.get("file_key") if isinstance(data, dict) else None
        if not isinstance(file_key, str) or not file_key.strip() or len(file_key) > 128:
            raise FeishuError("bot_response_invalid")
        return file_key.strip()

    @sensitive_variables()
    def send_file(
        self,
        receive_id: str,
        file_key: str,
        *,
        message_key: str,
        receive_id_type: str = "user_id",
    ) -> str:
        """向员工本人单聊发送文件消息（严禁发往群聊 chat_id）。"""
        if (
            not isinstance(receive_id, str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", receive_id)
            or receive_id_type not in {"user_id", "open_id"}
            or (receive_id_type == "user_id" and receive_id.startswith(("ou_", "on_", "oc_")))
            or (receive_id_type == "open_id" and not receive_id.startswith("ou_"))
        ):
            raise FeishuError("bot_recipient_invalid")
        if not isinstance(file_key, str) or not file_key.strip() or len(file_key) > 128:
            raise FeishuError("bot_content_invalid")
        if not isinstance(message_key, str) or not message_key.strip() or len(message_key) > 256:
            raise FeishuError("bot_message_key_invalid")
        uuid = hashlib.sha256(f"{self.app.app_id}:{message_key}".encode()).hexdigest()[:48]
        with httpx.Client(timeout=15, follow_redirects=False, transport=self.transport) as client:
            token = self._fetch_token(client)
            data = self._json(
                client,
                MESSAGE_URL,
                headers={"Authorization": f"Bearer {token}"},
                params={"receive_id_type": receive_id_type},
                json={
                    "receive_id": receive_id,
                    "msg_type": "file",
                    "content": json.dumps({"file_key": file_key.strip()}, ensure_ascii=False),
                    "uuid": uuid,
                },
            ).get("data")
        message_id = data.get("message_id") if isinstance(data, dict) else None
        if not isinstance(message_id, str) or not message_id.startswith("om_"):
            raise MessageDeliveryUnconfirmed("bot_response_invalid")
        return message_id

    @sensitive_variables()
    def _send(
        self,
        user_id,
        text,
        *,
        message_key,
        receive_id_type="user_id",
        card=False,
        allow_open_id=False,
    ):
        # open_id / union_id cannot be copied from another application's identity;
        # only explicitly verified same-app HR open_id may opt into allow_open_id=True.
        allowed_types = {"user_id", "chat_id"} | ({"open_id"} if allow_open_id else set())
        if (
            not isinstance(user_id, str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", user_id)
            or receive_id_type not in allowed_types
            or (receive_id_type == "user_id" and user_id.startswith(("ou_", "on_", "oc_")))
            or (receive_id_type == "chat_id" and not user_id.startswith("oc_"))
            or (receive_id_type == "open_id" and not user_id.startswith("ou_"))
        ):
            raise FeishuError("bot_recipient_invalid")
        if not isinstance(text, str) or not text.strip() or len(text.encode()) > 100000:
            raise FeishuError("bot_content_invalid")
        if not isinstance(message_key, str) or not message_key.strip() or len(message_key) > 256:
            raise FeishuError("bot_message_key_invalid")
        # Feishu deduplicates for one hour only; this does not replace ERP outbox state.
        uuid = hashlib.sha256(f"{self.app.app_id}:{message_key}".encode()).hexdigest()[:48]
        with httpx.Client(timeout=10, follow_redirects=False, transport=self.transport) as client:
            token = self._fetch_token(client)
            data = self._json(
                client,
                MESSAGE_URL,
                headers={"Authorization": f"Bearer {token}"},
                params={"receive_id_type": receive_id_type},
                json={
                    "receive_id": user_id,
                    "msg_type": "interactive" if card else "text",
                    "content": text if card else json.dumps({"text": text}, ensure_ascii=False),
                    "uuid": uuid,
                },
            ).get("data")
        message_id = data.get("message_id") if isinstance(data, dict) else None
        if not isinstance(message_id, str) or not message_id.startswith("om_"):
            raise MessageDeliveryUnconfirmed("bot_response_invalid")
        return message_id
