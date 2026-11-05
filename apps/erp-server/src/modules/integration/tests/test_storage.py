from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace

import pytest
from django.core.files.base import ContentFile
from pytest_mock import MockerFixture
from tos.enum import HttpMethodType
from tos.exceptions import TosServerError, make_server_error

from modules.integration.storage import TOSStorage


def missing_object_error(code: str = "NoSuchKey") -> TosServerError:
    response = SimpleNamespace(request_id="request-id", headers={}, status=404)
    return TosServerError(response, "missing", code, "host-id", "resource")


def empty_head_error(status: int = 404) -> TosServerError:
    response = SimpleNamespace(
        request_id="synthetic-head",
        headers={},
        status=status,
        read=lambda: b"",
    )
    return make_server_error(response)


class FakeObjectResponse:
    def __init__(self, body: bytes, content_type: str) -> None:
        self.content = BytesIO(body)
        self.content_length = len(body)
        self.content_type = content_type
        self.last_modified = datetime(2026, 9, 2, tzinfo=UTC)

    def read(self, amount: int | None = None) -> bytes:
        return self.content.read(amount)


class FakeTOSClient:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], tuple[bytes, str]] = {}
        self.last_put: dict | None = None
        self.last_signed_url: dict | None = None

    def put_object(self, bucket: str, key: str, **kwargs):
        body = kwargs["content"].read()
        self.objects[(bucket, key)] = (body, kwargs["content_type"])
        self.last_put = {"bucket": bucket, "key": key, **kwargs}
        return SimpleNamespace()

    def get_object(self, bucket: str, key: str) -> FakeObjectResponse:
        body, content_type = self.objects[(bucket, key)]
        return FakeObjectResponse(body, content_type)

    def head_object(self, bucket: str, key: str):
        try:
            body, content_type = self.objects[(bucket, key)]
        except KeyError:
            raise missing_object_error() from None
        return FakeObjectResponse(body, content_type)

    def delete_object(self, bucket: str, key: str) -> None:
        self.objects.pop((bucket, key), None)

    def pre_signed_url(self, method, bucket: str, key: str, **kwargs):
        self.last_signed_url = {
            "method": method,
            "bucket": bucket,
            "key": key,
            **kwargs,
        }
        return SimpleNamespace(signed_url=f"https://signed.example/{key}?signature=test")


def create_storage(client: FakeTOSClient, **kwargs) -> TOSStorage:
    storage = TOSStorage(
        endpoint="tos-cn-beijing.volces.com",
        region="cn-beijing",
        bucket_name="erp-private",
        access_key="test-access-key",
        secret_key="test-secret-key",
        key_prefix="tenant-a",
        **kwargs,
    )
    storage.__dict__["client"] = client
    return storage


def test_tos_storage_file_lifecycle() -> None:
    client = FakeTOSClient()
    storage = create_storage(client)

    name = storage.save("contracts/demo.txt", ContentFile(b"hello", name="demo.txt"))

    assert name == "contracts/demo.txt"
    assert storage.exists(name) is True
    assert storage.size(name) == 5
    assert storage.get_modified_time(name) == datetime(2026, 9, 2, tzinfo=UTC)
    assert client.last_put is not None
    assert client.last_put["key"] == "tenant-a/contracts/demo.txt"
    assert client.last_put["content_type"] == "text/plain"
    assert client.last_put["content_length"] == 5
    assert client.last_put["forbid_overwrite"] is True

    with storage.open(name) as opened:
        assert opened.read() == b"hello"

    assert storage.url(name) == (
        "https://signed.example/tenant-a/contracts/demo.txt?signature=test"
    )
    assert client.last_signed_url == {
        "method": HttpMethodType.Http_Method_Get,
        "bucket": "erp-private",
        "key": "tenant-a/contracts/demo.txt",
        "expires": 3600,
    }

    storage.delete(name)
    assert storage.exists(name) is False


def test_tos_storage_uses_signed_custom_domain() -> None:
    client = FakeTOSClient()
    storage = create_storage(
        client,
        custom_domain="files.example.com",
        signed_url_expire_seconds=600,
    )

    storage.url("payroll/private.pdf")

    assert client.last_signed_url is not None
    assert client.last_signed_url["expires"] == 600
    assert client.last_signed_url["alternative_endpoint"] == "files.example.com"
    assert client.last_signed_url["is_custom_domain"] is True


def test_tos_storage_does_not_hide_bucket_errors() -> None:
    client = FakeTOSClient()
    storage = create_storage(client)
    client.head_object = lambda *_args: (_ for _ in ()).throw(missing_object_error("NoSuchBucket"))

    with pytest.raises(TosServerError, match="NoSuchBucket"):
        storage.exists("contracts/demo.txt")


@pytest.mark.parametrize("code", ["", None])
def test_empty_head_404_is_missing_only_after_bucket_is_accessible(mocker, code):
    missing = empty_head_error()
    assert missing.code == ""
    missing.code = code
    client = SimpleNamespace(
        head_object=mocker.Mock(side_effect=missing),
        head_bucket=mocker.Mock(return_value=None),
    )
    storage = create_storage(client)

    assert storage.exists("contracts/missing.txt") is False
    client.head_bucket.assert_called_once_with("erp-private")


@pytest.mark.parametrize("code", ["", None])
@pytest.mark.parametrize("bucket_status", [404, 403, 503, "network"])
def test_ambiguous_object_404_propagates_bucket_failure(mocker, code, bucket_status):
    missing = empty_head_error()
    missing.code = code
    bucket_error = (
        OSError("synthetic bucket transport unavailable")
        if bucket_status == "network"
        else empty_head_error(bucket_status)
    )
    client = SimpleNamespace(
        head_object=mocker.Mock(side_effect=missing),
        head_bucket=mocker.Mock(side_effect=bucket_error),
    )
    storage = create_storage(client)

    with pytest.raises(type(bucket_error)) as observed:
        storage.exists("contracts/missing.txt")
    assert observed.value is bucket_error


@pytest.mark.parametrize("code", ["NoSuchKey", "NotFound"])
def test_explicit_missing_object_code_does_not_require_bucket_probe(mocker, code):
    client = SimpleNamespace(
        head_object=mocker.Mock(side_effect=missing_object_error(code)),
        head_bucket=mocker.Mock(side_effect=AssertionError("unexpected bucket probe")),
    )
    assert create_storage(client).exists("contracts/missing.txt") is False


@pytest.mark.parametrize(
    "status,code", [(404, "NoSuchBucket"), (404, "Unexpected"), (403, ""), (503, None)]
)
def test_other_object_head_errors_are_preserved(mocker, status, code):
    error = empty_head_error(status)
    error.code = code
    client = SimpleNamespace(
        head_object=mocker.Mock(side_effect=error),
        head_bucket=mocker.Mock(side_effect=AssertionError("unexpected bucket probe")),
    )
    with pytest.raises(TosServerError) as observed:
        create_storage(client).exists("contracts/missing.txt")
    assert observed.value is error


def test_tos_storage_builds_official_client(mocker: MockerFixture) -> None:
    client_class = mocker.patch("modules.integration.storage.tos.TosClientV2")
    storage = TOSStorage(
        endpoint="tos-cn-beijing.volces.com",
        region="cn-beijing",
        bucket_name="erp-private",
        access_key="test-access-key",
        secret_key="test-secret-key",
        security_token="temporary-token",
    )

    assert storage.client is client_class.return_value
    client_class.assert_called_once_with(
        "test-access-key",
        "test-secret-key",
        "tos-cn-beijing.volces.com",
        "cn-beijing",
        security_token="temporary-token",
    )


def test_reserved_filesystem_write_never_renames_or_overwrites(tmp_path):
    from django.core.files.storage import FileSystemStorage

    from modules.integration.storage import OwnedUploadConflict, save_owned_upload

    storage = FileSystemStorage(location=tmp_path)
    key = "controlled/reserved.csv"
    assert save_owned_upload(storage, key, ContentFile(b"original")) == key
    with pytest.raises(OwnedUploadConflict):
        save_owned_upload(storage, key, ContentFile(b"different"))
    assert storage.open(key).read() == b"original"
    assert len(list(tmp_path.rglob("*.csv"))) == 1
