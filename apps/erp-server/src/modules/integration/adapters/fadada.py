"""Server-side transport for FASC OpenAPI v5.1."""

import hmac
import json
import time
from hashlib import sha256
from uuid import uuid4

import httpx


class FadadaError(RuntimeError):
    """The provider request failed or returned an unexpected response."""


class FadadaClient:
    """Use the configured service URL, including any API path prefix."""

    def __init__(
        self,
        *,
        service_url: str,
        app_id: str,
        app_secret: str,
        http: httpx.Client,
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
        ):
            raise ValueError("Invalid Fadada application configuration")
        self._service_url = str(url).rstrip("/")
        self._app_id = app_id
        self._app_secret = app_secret
        self._http = http

    def get_access_token(self) -> str:
        data = self._post("/service/get-access-token")
        token = data.get("accessToken")
        if not isinstance(token, str) or not token.strip():
            raise FadadaError("Fadada response is missing the service access token")
        return token

    def create_from_template(self, token: str, payload: dict) -> dict:
        return self._post("/sign-task/create-with-template", token, payload)

    def start_task(self, token: str, payload: dict) -> dict:
        return self._post("/sign-task/start", token, payload)

    def get_signing_url(self, token: str, payload: dict) -> dict:
        return self._post("/sign-task/actor/get-url", token, payload)

    def get_task_detail(self, token: str, payload: dict) -> dict:
        return self._post("/sign-task/app/get-detail", token, payload)

    def get_download_url(self, token: str, payload: dict) -> dict:
        return self._post("/sign-task/owner/get-download-url", token, payload)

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
        parameters = "&".join(f"{key}={value}" for key, value in sorted((headers | fields).items()))
        key = hmac.digest(self._app_secret.encode(), timestamp.encode(), "sha256")
        headers["X-FASC-Sign"] = hmac.digest(
            key, sha256(parameters.encode()).hexdigest().encode(), "sha256"
        ).hex()

        try:
            response = self._http.post(
                self._service_url + path,
                headers=headers,
                data=fields,
                follow_redirects=False,
            )
        except httpx.RequestError:
            raise FadadaError("Fadada request outcome is unknown") from None
        if not response.is_success:
            raise FadadaError(f"Fadada HTTP status {response.status_code}")
        try:
            envelope = response.json()
        except ValueError:
            raise FadadaError("Fadada response is not valid JSON") from None
        if not isinstance(envelope, dict):
            raise FadadaError("Invalid Fadada response envelope")
        if envelope.get("code") != "100000":
            raise FadadaError("Fadada rejected the request")
        data = envelope.get("data")
        if data is None and path == "/sign-task/start":
            return {}
        if not isinstance(data, dict):
            raise FadadaError("Invalid Fadada response data")
        return data
