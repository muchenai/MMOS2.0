"""Django Storage adapter for Volcengine TOS."""

import mimetypes
import posixpath
from contextlib import suppress
from functools import cached_property

import tos
from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation
from django.core.files.base import File
from django.core.files.storage import FileSystemStorage, Storage
from django.utils.deconstruct import deconstructible
from tos.enum import HttpMethodType
from tos.exceptions import TosError, TosServerError

# 统一存储读写异常元组，覆盖本地 FileSystemStorage 与 TOS 异常。
STORAGE_IO_ERRORS: tuple[type[Exception], ...] = (OSError, TosError)


def validate_storage_key(name: str) -> None:
    if (
        not isinstance(name, str)
        or not name
        or "\\" in name
        or ":" in name
        or any(part in {"", ".", ".."} for part in name.split("/"))
        or any(ord(char) < 32 for char in name)
    ):
        raise SuspiciousFileOperation("unsafe_storage_key")


class OwnedUploadConflict(Exception):
    """The reserved key already exists; its ownership cannot be assumed."""


class _ExactFileSystemStorage(FileSystemStorage):
    def get_available_name(self, name, max_length=None):
        validate_storage_key(name)
        if self.exists(name) or (max_length is not None and len(name) > max_length):
            raise FileExistsError("reserved_upload_key_conflict")
        return name


def save_owned_upload(storage: Storage, name: str, content: File) -> str:
    """Save the exact reserved key without overwriting or silently choosing another name."""
    validate_storage_key(name)
    try:
        if storage.exists(name):
            raise OwnedUploadConflict("reserved_upload_key_conflict")
        if isinstance(storage, TOSStorage):
            return storage._save(name, content)
        if isinstance(storage, FileSystemStorage):
            exact = _ExactFileSystemStorage(
                location=storage.location,
                file_permissions_mode=storage.file_permissions_mode,
                directory_permissions_mode=storage.directory_permissions_mode,
            )
            return exact.save(name, content)
        raise ValueError("file_storage_backend_unsupported")
    except FileExistsError:
        raise OwnedUploadConflict("reserved_upload_key_conflict") from None
    except TosServerError as error:
        if error.status_code == 409:
            raise OwnedUploadConflict("reserved_upload_key_conflict") from None
        raise


class TOSObjectFile(File):
    """Expose a streaming TOS response as a Django file."""

    @property
    def size(self) -> int:
        return self.file.content_length

    @property
    def closed(self) -> bool:
        return bool(getattr(self.file.content, "closed", False))

    def close(self) -> None:
        close = getattr(self.file.content, "close", None)
        if close is not None:
            close()


@deconstructible
class TOSStorage(Storage):
    """Store private ERP files in Volcengine TOS and return signed URLs."""

    def __init__(
        self,
        *,
        endpoint: str | None = None,
        region: str | None = None,
        bucket_name: str | None = None,
        access_key: str | None = None,
        secret_key: str | None = None,
        security_token: str | None = None,
        key_prefix: str | None = None,
        custom_domain: str | None = None,
        signed_url_expire_seconds: int | None = None,
    ) -> None:
        self.endpoint = endpoint or settings.TOS_ENDPOINT
        self.region = region or settings.TOS_REGION
        self.bucket_name = bucket_name or settings.TOS_BUCKET_NAME
        self.access_key = access_key or settings.TOS_ACCESS_KEY
        self.secret_key = secret_key or settings.TOS_SECRET_KEY
        self.security_token = security_token or settings.TOS_SECURITY_TOKEN or None
        self.key_prefix = (key_prefix if key_prefix is not None else settings.TOS_KEY_PREFIX).strip(
            "/"
        )
        self.custom_domain = (
            custom_domain if custom_domain is not None else settings.TOS_CUSTOM_DOMAIN
        ).strip("/")
        self.signed_url_expire_seconds = (
            signed_url_expire_seconds
            if signed_url_expire_seconds is not None
            else settings.TOS_SIGNED_URL_EXPIRE_SECONDS
        )

    @cached_property
    def client(self) -> tos.TosClientV2:
        return tos.TosClientV2(
            self.access_key,
            self.secret_key,
            self.endpoint,
            self.region,
            security_token=self.security_token,
        )

    def _object_key(self, name: str) -> str:
        validate_storage_key(name)
        if self.key_prefix:
            validate_storage_key(self.key_prefix)
        normalized_name = name
        if not self.key_prefix:
            return normalized_name
        return posixpath.join(self.key_prefix, normalized_name)

    def _open(self, name: str, mode: str = "rb") -> TOSObjectFile:
        if mode not in {"r", "rb"}:
            raise ValueError("TOSStorage only supports read mode when opening files")
        response = self.client.get_object(self.bucket_name, self._object_key(name))
        return TOSObjectFile(response, name=name)

    def _save(self, name: str, content: File) -> str:
        with suppress(AttributeError, OSError):
            content.seek(0)

        content_type = getattr(content, "content_type", None)
        if not content_type:
            content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"

        self.client.put_object(
            self.bucket_name,
            self._object_key(name),
            content=content,
            content_length=getattr(content, "size", None),
            content_type=content_type,
            forbid_overwrite=True,
        )
        return name.replace("\\", "/")

    def delete(self, name: str) -> None:
        self.client.delete_object(self.bucket_name, self._object_key(name))

    def exists(self, name: str) -> bool:
        try:
            self.client.head_object(self.bucket_name, self._object_key(name))
        except TosServerError as exc:
            if exc.status_code == 404 and exc.code in {"NoSuchKey", "NotFound"}:
                return False
            if exc.status_code == 404 and exc.code in {"", None}:
                # HEAD errors can have no body/code. Prove bucket accessibility
                # before interpreting this ambiguous 404 as a missing object.
                self.client.head_bucket(self.bucket_name)
                return False
            raise
        return True

    def size(self, name: str) -> int:
        response = self.client.head_object(self.bucket_name, self._object_key(name))
        return response.content_length

    def get_modified_time(self, name: str):
        response = self.client.head_object(self.bucket_name, self._object_key(name))
        return response.last_modified

    def url(self, name: str) -> str:
        object_key = self._object_key(name)
        options = {}
        if self.custom_domain:
            options = {
                "alternative_endpoint": self.custom_domain,
                "is_custom_domain": True,
            }
        response = self.client.pre_signed_url(
            HttpMethodType.Http_Method_Get,
            self.bucket_name,
            object_key,
            expires=self.signed_url_expire_seconds,
            **options,
        )
        return response.signed_url
