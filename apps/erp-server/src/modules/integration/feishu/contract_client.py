"""Bounded finance-only Bitable reads with explicit tenant proof."""

import atexit
import hashlib
import json
import re
import threading
import time
from decimal import Decimal

import httpx
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from ..use_cases.contract_fields import ContractFieldError, validate_contract_mapping
from .apps import business_app
from .contract_values import normalize_record, validate_metadata
from .oauth_client import TENANT_TOKEN_URL

_ROOT = "https://open.feishu.cn/open-apis/"
_MAX_BODY = 4_194_304
_MAX_PAGES = 100
_MAX_RECORDS = 10_000
_TOKEN_CACHE_TTL_SECONDS = 600
_TOKEN_ERROR_CODES = {99991661, 99991663, 99991664, 99991668}
_ID = re.compile(r"[A-Za-z0-9_-]{1,256}\Z", re.ASCII)

_HTTP_LOCK = threading.Lock()
_SHARED_CLIENT: httpx.Client | None = None
_TOKEN_CACHE: dict[tuple[str, str, str], tuple[str, float]] = {}


def _shared_http_client() -> httpx.Client:
    global _SHARED_CLIENT
    with _HTTP_LOCK:
        if _SHARED_CLIENT is None or _SHARED_CLIENT.is_closed:
            _SHARED_CLIENT = httpx.Client(timeout=15, follow_redirects=False)
        return _SHARED_CLIENT


def _close_shared_http_client() -> None:
    global _SHARED_CLIENT
    with _HTTP_LOCK:
        if _SHARED_CLIENT is not None and not _SHARED_CLIENT.is_closed:
            _SHARED_CLIENT.close()
        _SHARED_CLIENT = None


atexit.register(_close_shared_http_client)


def clear_bitable_reader_caches() -> None:
    """Clear pooled Feishu tokens and HTTP clients (intended for tests)."""
    _close_shared_http_client()
    with _HTTP_LOCK:
        _TOKEN_CACHE.clear()


class ContractClientError(ValueError):
    pass


def _identifier(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ContractClientError("contract_source_invalid")
    return value


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


class BitableViewReader:
    def __init__(self, source, *, app_profile, transport=None, table_only=False, timeout=15):
        self.app = business_app(app_profile)
        if not self.app.app_id or not self.app.app_secret or self.app.app_id != source.app_id:
            raise ContractClientError("contract_app_invalid")
        self.tenant = _identifier(source.tenant_key)
        if self.tenant not in settings.FEISHU_ALLOWED_TENANT_KEYS:
            raise ContractClientError("contract_tenant_invalid")
        self.base = _identifier(source.base_id)
        self.table = _identifier(source.table_id)
        self.view = None if table_only else _identifier(source.view_id)
        self.transport = transport
        self.timeout = timeout
        self._token = None
        self._token_cache_key = None

    def _evict_cached_token(self):
        if self._token_cache_key is not None:
            with _HTTP_LOCK:
                _TOKEN_CACHE.pop(self._token_cache_key, None)
            self._token = None

    def _stream_once(self, method, url, **kwargs):
        if self.transport is None:
            client = _shared_http_client()
            with client.stream(method, url, timeout=self.timeout, **kwargs) as response:
                return self._read_response(response)
        with (
            httpx.Client(
                timeout=self.timeout, follow_redirects=False, transport=self.transport
            ) as client,
            client.stream(method, url, **kwargs) as response,
        ):
            return self._read_response(response)

    def _read_response(self, response):
        if response.status_code == 401:
            raise ContractClientError("contract_token_rejected")
        if response.status_code != 200:
            raise ContractClientError("contract_source_unavailable")
        body = bytearray()
        for chunk in response.iter_bytes(chunk_size=65536):
            body.extend(chunk)
            if len(body) > _MAX_BODY:
                raise ContractClientError("contract_source_limit")
        data = json.loads(body, parse_float=Decimal, object_pairs_hook=_pairs)
        if type(data) is not dict or type(data.get("code")) is not int:
            raise ContractClientError("contract_source_invalid")
        if data["code"] in _TOKEN_ERROR_CODES:
            raise ContractClientError("contract_token_rejected")
        if data["code"] != 0:
            raise ContractClientError("contract_source_rejected")
        return data

    @sensitive_variables()
    def _request(self, method, url, *, _retry_auth=True, **kwargs):
        try:
            return self._stream_once(method, url, **kwargs)
        except ContractClientError as exc:
            if str(exc) != "contract_token_rejected":
                raise
            used_cached = self._token_cache_key is not None and _retry_auth and "headers" in kwargs
            self._evict_cached_token()
            if used_cached:
                self._authenticate()
                next_headers = {**kwargs["headers"], "Authorization": f"Bearer {self._token}"}
                return self._request(
                    method, url, _retry_auth=False, **{**kwargs, "headers": next_headers}
                )
            raise ContractClientError("contract_source_rejected") from None
        except (httpx.HTTPError, UnicodeError, json.JSONDecodeError, RecursionError):
            raise ContractClientError("contract_source_unavailable") from None
        except ValueError as exc:
            if isinstance(exc, ContractClientError):
                raise
            raise ContractClientError("contract_source_invalid") from None

    @sensitive_variables()
    def _authenticate(self):
        if self._token is not None:
            return
        cache_key = None
        if self.transport is None:
            secret_digest = hashlib.sha256(self.app.app_secret.encode()).hexdigest()[:16]
            cache_key = (self.app.app_id, secret_digest, self.tenant)
            now = time.monotonic()
            with _HTTP_LOCK:
                cached = _TOKEN_CACHE.get(cache_key)
                if cached and cached[1] > now:
                    self._token = cached[0]
                    self._token_cache_key = cache_key
                    return
        data = self._request(
            "POST",
            TENANT_TOKEN_URL,
            json={"app_id": self.app.app_id, "app_secret": self.app.app_secret},
        )
        token = data.get("tenant_access_token")
        if (
            not isinstance(token, str)
            or not token
            or len(token) > 4096
            or not token.isascii()
            or any(ord(c) <= 32 or ord(c) == 127 for c in token)
        ):
            raise ContractClientError("contract_source_invalid")
        data = self._request(
            "GET", _ROOT + "tenant/v2/tenant/query", headers={"Authorization": f"Bearer {token}"}
        )
        tenant = data.get("data", {}).get("tenant", {}) if type(data.get("data")) is dict else {}
        if type(tenant) is not dict or tenant.get("tenant_key") != self.tenant:
            raise ContractClientError("contract_tenant_invalid")
        self._token = token
        if cache_key is not None:
            self._token_cache_key = cache_key
            with _HTTP_LOCK:
                _TOKEN_CACHE[cache_key] = (token, time.monotonic() + _TOKEN_CACHE_TTL_SECONDS)

    @sensitive_variables()
    def _pages(self, kind, names=None, *, filter=None, automatic_fields=False):
        self._authenticate()
        prefix = f"{_ROOT}bitable/v1/apps/{self.base}/tables/{self.table}/"
        is_metadata = kind == "fields"
        url = prefix + ("fields" if is_metadata else "records/search")
        token = None
        seen = set()
        total = 0
        for _ in range(_MAX_PAGES):
            params = {"page_size": 100 if is_metadata else 500}
            if token:
                params["page_token"] = token
            if is_metadata and self.view:
                params["view_id"] = self.view
            kwargs = {"params": params, "headers": {"Authorization": f"Bearer {self._token}"}}
            if not is_metadata:
                kwargs["json"] = {"field_names": names}
                if self.view:
                    kwargs["json"]["view_id"] = self.view
                if filter is not None:
                    kwargs["json"]["filter"] = filter
                if automatic_fields or filter is not None:
                    kwargs["json"]["automatic_fields"] = True
            data = self._request("GET" if is_metadata else "POST", url, **kwargs).get("data")
            if (
                type(data) is not dict
                or type(data.get("items")) is not list
                or type(data.get("has_more")) is not bool
            ):
                raise ContractClientError("contract_pagination_invalid")
            items = data["items"]
            total += len(items)
            if total > _MAX_RECORDS or len(items) > params["page_size"]:
                raise ContractClientError("contract_source_limit")
            yield items
            if not data["has_more"]:
                return
            token = data.get("page_token")
            if not isinstance(token, str) or not token or len(token) > 1024 or token in seen:
                raise ContractClientError("contract_pagination_invalid")
            seen.add(token)
        raise ContractClientError("contract_source_limit")

    def fields(self):
        return [field for page in self._pages("fields") for field in page]

    def record_pages(self, names, *, filter=None, automatic_fields=False):
        return self._pages("records", names, filter=filter, automatic_fields=automatic_fields)

    @sensitive_variables()
    def download_attachment(self, token, field_id, record_id, *, max_bytes):
        token, field_id, record_id = map(_identifier, (token, field_id, record_id))
        if type(max_bytes) is not int or not 0 < max_bytes <= 100 * 1024 * 1024:
            raise ContractClientError("contract_attachment_limit")
        self._authenticate()
        extra = {
            "bitablePerm": {"tableId": self.table, "attachments": {field_id: {record_id: [token]}}}
        }
        try:
            with (
                httpx.Client(
                    timeout=60, follow_redirects=False, transport=self.transport
                ) as client,
                client.stream(
                    "GET",
                    f"{_ROOT}drive/v1/medias/{token}/download",
                    params={"extra": json.dumps(extra)},
                    headers={"Authorization": f"Bearer {self._token}"},
                ) as response,
            ):
                if response.status_code in {401, 403}:
                    raise ContractClientError("contract_attachment_permission")
                if response.status_code != 200:
                    raise ContractClientError("contract_attachment_source_unavailable")
                body = bytearray()
                for chunk in response.iter_bytes(chunk_size=65536):
                    if len(body) + len(chunk) > max_bytes:
                        raise ContractClientError("contract_attachment_limit")
                    body.extend(chunk)
                if not body:
                    raise ContractClientError("contract_attachment_empty")
                return bytes(body)
        except httpx.HTTPError:
            raise ContractClientError("contract_attachment_source_unavailable") from None


class ContractClient(BitableViewReader):
    def __init__(self, source, *, transport=None):
        super().__init__(source, app_profile="finance", transport=transport)

    def metadata(self, mapping):
        return validate_metadata(mapping, self.fields())

    def records(self, mapping, schema):
        mapping = validate_contract_mapping(mapping)
        names = [schema[fid]["name"] for fid in mapping.values()]
        for page in self.record_pages(names):
            projected = []
            for item in page:
                if type(item) is not dict:
                    raise ContractClientError("contract_source_invalid")
                record_id = _identifier(item.get("record_id"))
                try:
                    values = normalize_record(mapping, schema, item.get("fields"))
                except ContractFieldError as exc:
                    values = exc
                projected.append((record_id, values))
            yield projected
