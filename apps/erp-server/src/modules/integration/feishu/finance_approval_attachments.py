"""Approval attachment locators and bounded downloads; never expose signed URLs."""

import hashlib
import re
from urllib.parse import urlsplit

import httpx
from django.views.decorators.debug import sensitive_variables

from ..dto.finance_approval_source import FinanceApprovalSourceError

MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024


def validated_url(value):
    if not isinstance(value, str):
        raise FinanceApprovalSourceError("finance_approval_attachment_unconfirmed")
    try:
        url = urlsplit(value)
        host = (url.hostname or "").lower()
        allowed = host.endswith((".feishu.cn", ".feishucdn.com", ".larksuite.com"))
        if (
            len(value) > 8192
            or any(ord(char) <= 32 or ord(char) == 127 for char in value)
            or url.scheme != "https"
            or not allowed
            or url.username is not None
            or url.password is not None
            or url.port not in (None, 443)
            or not url.path
        ):
            raise ValueError
        # Validate the entire input first. Keep the signed request target byte-for-byte.
        return value.partition("#")[0]
    except (TypeError, ValueError):
        raise FinanceApprovalSourceError("finance_approval_attachment_unconfirmed") from None


def attachment_reference(value):
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        return value
    url = urlsplit(validated_url(value))
    # Signed query parameters expire. Stable path identifies the file across token refreshes.
    # Feishu rotates the CDN host used for the same attachment. The path is the
    # stable file locator, while the host and query are delivery details.
    stable = url.path
    return "urlsha256-" + hashlib.sha256(stable.encode()).hexdigest()


@sensitive_variables()
def download_attachment_bytes(value, *, transport=None):
    url = validated_url(value)
    try:
        with (
            httpx.Client(
                timeout=15, follow_redirects=False, trust_env=False, transport=transport
            ) as client,
            client.stream("GET", url) as response,
        ):
            if response.status_code in (401, 403, 404, 410):
                raise FinanceApprovalSourceError("finance_approval_attachment_expired")
            if response.status_code != 200:
                raise FinanceApprovalSourceError("finance_approval_attachment_unavailable")
            data = bytearray()
            for chunk in response.iter_bytes(chunk_size=65536):
                data.extend(chunk)
                if len(data) > MAX_ATTACHMENT_BYTES:
                    raise FinanceApprovalSourceError("finance_approval_attachment_too_large")
            if not data:
                raise FinanceApprovalSourceError("finance_approval_attachment_unavailable")
            # Download as opaque bytes; no source HTML, filename, MIME or credentials execute.
            return bytes(data)
    except httpx.HTTPError:
        raise FinanceApprovalSourceError("finance_approval_attachment_unavailable") from None
