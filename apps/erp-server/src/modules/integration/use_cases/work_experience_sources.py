"""Internal resume access for the HR worker, independent of browser download grants."""

from collections.abc import Callable
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import PurePath

from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from ..feishu.contract_client import BitableViewReader, ContractClientError
from ..work_experience_provider import MAX_RESUME_BYTES, ResumeError
from .candidate_source import read_candidate_attachment
from .personnel_source_preflight import _source, _valid_id, read_personnel_record

CANDIDATE_FIELD = "resume_attachment"
PERSONNEL_FIELD = "简历汇总"
PERSONNEL_FIELD_ID = "fldJKhiU1w"
_MAX_ATTACHMENTS = 8
_SUPPORTED_EXTENSIONS = {"", ".pdf", ".docx", ".txt", ".png", ".jpg", ".jpeg", ".jfif", ".webp"}
_NON_RESUME_KEYWORDS = (
    "作品集",
    "portfolio",
    "portofolio",
    "剧本",
    "拆片",
    "效果图",
    "概设",
    "翻译成果",
    "美学解读",
    "专八",
    "雅思",
    "ielts",
    "jlpt",
    "证书",
    "成绩单",
)


@dataclass(frozen=True)
class ResumeSource:
    fingerprint: str
    read: Callable[[], dict | list[dict]] = field(repr=False)


def _fingerprint(item):
    return sha256(item["file_token"].encode()).hexdigest()


def _bundle_fingerprint(items):
    if len(items) == 1:
        return _fingerprint(items[0])
    joined = ":".join(sorted(_fingerprint(item) for item in items))
    return sha256(joined.encode()).hexdigest()


def _is_non_resume_name(item):
    name = (item.get("name") or "").lower()
    return any(keyword in name for keyword in _NON_RESUME_KEYWORDS)


def _filter_candidates(files):
    if len(files) == 1:
        return files
    supported = [
        i for i in files if PurePath(i.get("name") or "").suffix.lower() in _SUPPORTED_EXTENSIONS
    ]
    if not supported:
        raise ResumeError("resume_format_unsupported")
    sized = [
        i
        for i in supported
        if not (isinstance(i.get("size"), int) and i["size"] > MAX_RESUME_BYTES)
    ]
    if not sized:
        raise ResumeError("resume_size_invalid")
    if len(sized) > 1:
        preferred = [i for i in sized if not _is_non_resume_name(i)]
        if preferred:
            sized = preferred
    if len(sized) > 1 and all(
        type(i.get("upload_time")) is int and i["upload_time"] > 0 for i in sized
    ):
        latest = max(i["upload_time"] for i in sized)
        newest = [i for i in sized if i["upload_time"] == latest]
        if len(newest) == 1:
            return newest
    if len(sized) > _MAX_ATTACHMENTS:
        raise ResumeError("resume_too_many_attachments")
    return sized


@sensitive_variables()
def _attachments(value, fingerprint):
    if isinstance(value, dict) and value.get("type") == 17:
        value = value.get("value")
    if not isinstance(value, list):
        return []
    files = [i for i in value if isinstance(i, dict) and _valid_id(i.get("file_token"))]
    if not files:
        return []
    if fingerprint:
        single = next((i for i in files if _fingerprint(i) == fingerprint), None)
        if single is not None:
            return [single]
        candidates = _filter_candidates(files)
        return candidates if _bundle_fingerprint(candidates) == fingerprint else []
    return _filter_candidates(files)


@sensitive_variables()
def candidate_resume_source(source, record_id, attachments, fingerprint=""):
    items = _attachments(attachments, fingerprint)
    if not items:
        if fingerprint:
            raise ResumeError("source_attachment_changed")
        return None
    key = _bundle_fingerprint(items)
    item_keys = [_fingerprint(item) for item in items]

    def read():
        loaded = []
        for item_key in item_keys:
            try:
                loaded.append(
                    read_candidate_attachment(
                        source,
                        record_id,
                        CANDIDATE_FIELD,
                        item_key,
                        max_bytes=MAX_RESUME_BYTES,
                        expected_field_id="fldPzCOSU0",
                    )
                )
            except ValueError as exc:
                if str(exc) in {
                    "candidate_attachment_unavailable",
                    "candidate_configuration_changed",
                }:
                    raise ResumeError("source_attachment_changed") from None
                raise ResumeError("resume_source_unavailable", retryable=True) from None
        return loaded[0] if len(loaded) == 1 else loaded

    return ResumeSource(key, read)


@sensitive_variables()
def personnel_resume_source(employee_no, fingerprint="", *, transport=None):
    config = settings.FEISHU_PERSONNEL_SOURCE
    if config.get("fields", {}).get(PERSONNEL_FIELD) != PERSONNEL_FIELD_ID:
        raise ResumeError("personnel_resume_mapping_unverified")
    try:
        row = read_personnel_record(
            employee_no, transport=transport, only_fields=(PERSONNEL_FIELD,)
        )
    except ValueError as exc:
        if str(exc) == "personnel_record_not_found":
            if fingerprint:
                raise ResumeError("source_attachment_changed") from None
            return None
        if str(exc) == "personnel_record_ambiguous":
            raise ResumeError("personnel_source_identity_conflict") from None
        raise ResumeError("resume_source_unavailable", retryable=True) from None
    items = _attachments(row["fields"].get(PERSONNEL_FIELD), fingerprint)
    if not items:
        if fingerprint:
            raise ResumeError("source_attachment_changed")
        return None
    record_id = row["source_record_id"]
    key = _bundle_fingerprint(items)
    downloads = [
        (item["file_token"], item.get("name") if isinstance(item.get("name"), str) else "resume")
        for item in items
    ]

    @sensitive_variables()
    def read():
        if config != settings.FEISHU_PERSONNEL_SOURCE:
            raise ResumeError("source_attachment_changed")
        try:
            reader = BitableViewReader(_source(config), app_profile="hr", transport=transport)
            loaded = [
                {
                    "content": reader.download_attachment(
                        token, PERSONNEL_FIELD_ID, record_id, max_bytes=MAX_RESUME_BYTES
                    ),
                    "name": name or "resume",
                }
                for token, name in downloads
            ]
        except (ContractClientError, ValueError):
            raise ResumeError("resume_source_unavailable", retryable=True) from None
        return loaded[0] if len(loaded) == 1 else loaded

    return ResumeSource(key, read)
