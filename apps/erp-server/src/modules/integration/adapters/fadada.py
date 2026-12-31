"""Server-side transport for the FASC OpenAPI v5.1."""

from __future__ import annotations

import hmac
import json
import logging
import time
from hashlib import sha256
from threading import RLock
from uuid import uuid4

import httpx

logger = logging.getLogger("modules.integration.fadada")

_TOKEN_CACHE: dict[tuple[str, str, str], tuple[str, float]] = {}
_TOKEN_CACHE_LOCK = RLock()
_TOKEN_TTL_SECONDS = 7200
_TOKEN_REFRESH_SKEW_SECONDS = 60
_DEFAULT_DOWNLOAD_MAX_BYTES = 50 * 1024 * 1024
_DEFAULT_UPLOAD_MAX_BYTES = 50 * 1024 * 1024


def compute_fasc_v51_signature(params: dict[str, str], *, timestamp: str, app_secret: str) -> str:
    """Compute the FASC OpenAPI v5.1 HMAC-SHA256 signature.

    Matches the official Fadada FASC v5.1 SDKs (Python/Java/Node/Go/PHP):
    1. Sort non-empty parameter keys in ASCII order and join with ``&``.
    2. Compute the lowercase SHA-256 hex digest of the canonical string.
    3. Derive the temporary signing key via ``HMAC-SHA256(key=app_secret, msg=timestamp)``.
    4. Sign the SHA-256 hex digest via ``HMAC-SHA256(key=temp_key, msg=digest_hex)``.
    """

    parameters = "&".join(f"{key}={value}" for key, value in sorted(params.items()) if value != "")
    key = hmac.digest(app_secret.encode("utf-8"), timestamp.encode("utf-8"), "sha256")
    return hmac.digest(
        key, sha256(parameters.encode("utf-8")).hexdigest().encode("utf-8"), "sha256"
    ).hex()


class FadadaError(RuntimeError):
    """The provider request failed or returned an unexpected response."""

    def __init__(self, message: str, *, code: str | None = None, request_id: str | None = None):
        super().__init__(message)
        self.code = code
        self.request_id = request_id


class FadadaClient:
    """Use the configured service URL, including any API path prefix.

    The client accepts an injected ``httpx.Client`` for tests. Production calls use a
    short-lived client per request so a provider instance created by the Django service
    factory cannot leak sockets across Celery tasks.
    """

    def __init__(
        self,
        *,
        service_url: str,
        app_id: str,
        app_secret: str,
        http: httpx.Client | None = None,
        timeout: float = 15.0,
        download_max_bytes: int = _DEFAULT_DOWNLOAD_MAX_BYTES,
        upload_max_bytes: int = _DEFAULT_UPLOAD_MAX_BYTES,
    ):
        url = httpx.URL(service_url)
        if (
            url.scheme != "https"
            or not url.host
            or url.userinfo
            or url.query
            or url.fragment
            or not app_id.strip()
            or not app_secret.strip()
            or timeout <= 0
            or download_max_bytes <= 0
            or upload_max_bytes <= 0
        ):
            raise ValueError("Invalid Fadada application configuration")
        self._service_url = str(url).rstrip("/")
        self._app_id = app_id.strip()
        self._app_secret = app_secret.strip()
        self._http = http
        self._timeout = timeout
        self._download_max_bytes = download_max_bytes
        self._upload_max_bytes = upload_max_bytes

    @classmethod
    def clear_token_cache(cls):
        """Clear process-local tokens; exposed for tests and controlled rotation."""

        with _TOKEN_CACHE_LOCK:
            _TOKEN_CACHE.clear()

    def get_access_token(self) -> str:
        cache_key = (self._service_url, self._app_id, self._app_secret)
        now = time.monotonic()
        with _TOKEN_CACHE_LOCK:
            cached = _TOKEN_CACHE.get(cache_key)
            if cached and cached[1] > now + _TOKEN_REFRESH_SKEW_SECONDS:
                return cached[0]

        data = self._post("/service/get-access-token")
        token = data.get("accessToken")
        if not isinstance(token, str) or not token.strip():
            raise FadadaError("Fadada response is missing the service access token")
        expires_in = data.get("expiresIn", _TOKEN_TTL_SECONDS)
        try:
            expires_in = int(expires_in)
        except (TypeError, ValueError):
            expires_in = _TOKEN_TTL_SECONDS
        expires_in = max(_TOKEN_REFRESH_SKEW_SECONDS + 1, expires_in)
        with _TOKEN_CACHE_LOCK:
            _TOKEN_CACHE[cache_key] = (token, time.monotonic() + expires_in)
        return token

    def create_from_template(self, token: str, payload: dict) -> dict:
        return self._post("/sign-task/create-with-template", token, payload)

    def start_task(self, token: str, payload: dict) -> dict:
        return self._post("/sign-task/start", token, payload)

    def get_signing_url(self, token: str, payload: dict) -> dict:
        return self._post("/sign-task/actor/get-url", token, payload)

    def get_task_detail(self, token: str, payload: dict) -> dict:
        # This is the current v5.1 endpoint. ``/sign-task/app/get-detail`` is the
        # legacy SDK path and is not used by the real provider.
        return self._post("/sign-task/get-detail", token, payload)

    def list_task_actors(self, token: str, task_id: str) -> list[dict]:
        result = self._post("/sign-task/actor/list", token, {"signTaskId": task_id})
        actors = result.get("items")
        if not isinstance(actors, list) or not all(isinstance(a, dict) for a in actors):
            raise FadadaError("Invalid Fadada task actor list")
        return actors

    def get_download_url(self, token: str, payload: dict) -> dict:
        return self._post("/sign-task/owner/get-download-url", token, payload)

    def list_templates(
        self, token: str, payload: dict | None = None, *, owner_id: dict | None = None
    ) -> dict:
        """Return one page of sign templates owned by ``owner_id``.

        The owner filter is not optional in practice: without ``ownerId`` the API
        answers ``totalCount=0`` even when the template is published and valid under
        the application's own enterprise. Pass ``{"idType": "corp", "openId": ...}``.
        """

        body = dict(payload or {"pageNo": 1, "pageSize": 100})
        if owner_id and "ownerId" not in body:
            body["ownerId"] = owner_id
        return self._post("/sign-template/get-list", token, body)

    def get_template_detail(
        self, token: str, template_id: str, *, owner_id: dict | None = None
    ) -> dict:
        """Return one template; ``owner_id`` is required for the same reason as above.

        Without it the API reports ``211403 签署模板不存在`` for a template that exists.
        """

        payload: dict = {"signTemplateId": template_id}
        if owner_id:
            payload["ownerId"] = owner_id
        return self._post("/sign-template/get-detail", token, payload)

    def get_upload_url(self, token: str, *, file_type: str = "doc") -> dict:
        return self._post("/file/get-upload-url", token, {"fileType": file_type})

    def process_file(self, token: str, payload: dict) -> dict:
        return self._post("/file/process", token, payload)

    def get_keyword_positions(self, token: str, payload: dict) -> dict:
        """Query exact (pageNo, x, y) coordinates for anchor keywords in a processed PDF."""

        return self._post("/file/get-keyword-positions", token, payload)

    def create_task(self, token: str, payload: dict) -> dict:
        """Create a sign task from processed files, without any Fadada template."""

        return self._post("/sign-task/create", token, payload)

    def cancel_task(self, token: str, payload: dict) -> dict:
        """Cancel an in-progress signing task via FASC v5.1 /sign-task/cancel."""

        return self._post("/sign-task/cancel", token, payload)

    def upload_file(
        self,
        upload_url: str,
        content: bytes,
        *,
        content_type: str = "application/pdf",
    ) -> None:
        """PUT bytes to the short-lived upload URL returned by ``get_upload_url``.

        The URL is a signed object-storage URL on a Fadada host, so a query string is
        expected. Anything else is rejected for the same reason as downloads.
        """

        url = httpx.URL(upload_url)
        host = (url.host or "").lower().rstrip(".")
        if (
            url.scheme != "https"
            or not host
            or url.userinfo
            or not (host == "fadada.com" or host.endswith(".fadada.com"))
        ):
            raise FadadaError("Fadada returned an invalid upload URL")
        if not isinstance(content, (bytes, bytearray)) or not content:
            raise FadadaError("Fadada upload content is empty")
        if len(content) > self._upload_max_bytes:
            raise FadadaError("Fadada upload content is too large")
        try:
            response = self._request_put(
                str(url), headers={"Content-Type": content_type}, content=bytes(content)
            )
        except httpx.RequestError:
            raise FadadaError("Fadada upload outcome is unknown") from None
        if not response.is_success:
            logger.warning("fadada_upload result=http_error status=%s", response.status_code)
            raise FadadaError(f"Fadada upload failed with HTTP status {response.status_code}")

    def download_file(self, download_url: str) -> bytes:
        """Download a vendor URL after checking its scheme and host.

        Fadada returns short-lived signed URLs on a Fadada-owned host. Redirects and
        other hosts are rejected so a compromised or malformed provider response cannot
        turn this integration into an arbitrary URL fetcher.
        """

        url = httpx.URL(download_url)
        host = (url.host or "").lower().rstrip(".")
        if (
            url.scheme != "https"
            or not host
            or url.userinfo
            or not (host == "fadada.com" or host.endswith(".fadada.com"))
        ):
            raise FadadaError("Fadada returned an invalid download URL")
        try:
            response = self._request_get(str(url))
        except httpx.RequestError:
            raise FadadaError("Fadada document download failed") from None
        if not response.is_success:
            raise FadadaError("Fadada document download failed")
        raw_length = response.headers.get("content-length")
        try:
            if raw_length is not None and int(raw_length) > self._download_max_bytes:
                raise FadadaError("Fadada document is too large")
        except ValueError:
            pass

        content = bytearray()
        for chunk in response.iter_bytes(1024 * 1024):
            content.extend(chunk)
            if len(content) > self._download_max_bytes:
                raise FadadaError("Fadada document is too large")
        return bytes(content)

    def _request_get(self, url: str) -> httpx.Response:
        if self._http is not None:
            return self._http.get(url, follow_redirects=False)
        with httpx.Client(timeout=self._timeout, follow_redirects=False) as client:
            return client.get(url)

    def _request_post(self, url: str, *, headers: dict[str, str], data: dict) -> httpx.Response:
        if self._http is not None:
            return self._http.post(url, headers=headers, data=data, follow_redirects=False)
        with httpx.Client(timeout=self._timeout, follow_redirects=False) as client:
            return client.post(url, headers=headers, data=data)

    def _request_put(self, url: str, *, headers: dict[str, str], content: bytes) -> httpx.Response:
        if self._http is not None:
            return self._http.put(url, headers=headers, content=content, follow_redirects=False)
        with httpx.Client(timeout=self._timeout, follow_redirects=False) as client:
            return client.put(url, headers=headers, content=content)

    def _post(
        self,
        path: str,
        token: str | None = None,
        payload: dict | None = None,
    ) -> dict:
        timestamp = str(round(time.time() * 1000))
        headers = {
            "X-FASC-App-Id": self._app_id,
            "X-FASC-Api-SubVersion": "5.1",
            "X-FASC-Nonce": uuid4().hex,
            "X-FASC-Sign-Type": "HMAC-SHA256",
            "X-FASC-Timestamp": timestamp,
        }
        if token is None and payload is None:
            headers["X-FASC-Grant-Type"] = "client_credential"
        elif isinstance(token, str) and token.strip() and payload is not None:
            headers["X-FASC-AccessToken"] = token
        else:
            raise ValueError("A service access token and payload are required")

        # Sign the exact JSON string sent as the bizContent form field.
        fields = {} if payload is None else {"bizContent": json.dumps(payload, allow_nan=False)}
        headers["X-FASC-Sign"] = compute_fasc_v51_signature(
            headers | fields, timestamp=timestamp, app_secret=self._app_secret
        )

        try:
            response = self._request_post(self._service_url + path, headers=headers, data=fields)
        except httpx.RequestError:
            logger.warning("fadada_request path=%s result=unknown", path)
            raise FadadaError("Fadada request outcome is unknown") from None
        request_id = response.headers.get("X-FASC-Request-Id")
        if not response.is_success:
            logger.warning(
                "fadada_request path=%s result=http_error status=%s request_id=%s",
                path,
                response.status_code,
                request_id or "-",
            )
            raise FadadaError(f"Fadada HTTP status {response.status_code}", request_id=request_id)
        try:
            envelope = response.json()
        except ValueError:
            logger.warning(
                "fadada_request path=%s result=invalid_json request_id=%s",
                path,
                request_id or "-",
            )
            raise FadadaError("Fadada response is not valid JSON", request_id=request_id) from None
        if not isinstance(envelope, dict):
            raise FadadaError("Invalid Fadada response envelope", request_id=request_id)
        code = envelope.get("code")
        logger.info(
            "fadada_request path=%s result=%s code=%s request_id=%s",
            path,
            "accepted" if code == "100000" else "rejected",
            code if isinstance(code, str) else "-",
            request_id or "-",
        )
        if code != "100000":
            safe_code = code if isinstance(code, str) else None
            raise FadadaError("Fadada rejected the request", code=safe_code, request_id=request_id)
        data = envelope.get("data")
        if data is None and path in {"/sign-task/start", "/sign-task/cancel"}:
            return {}
        if isinstance(data, list) and path in {
            "/file/get-keyword-positions",
            "/sign-task/actor/list",
        }:
            return {"items": data}
        if not isinstance(data, dict):
            raise FadadaError("Invalid Fadada response data", request_id=request_id)
        return data
