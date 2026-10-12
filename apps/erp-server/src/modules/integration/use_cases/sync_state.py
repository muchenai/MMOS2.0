"""无副作用状态门槛。

只供本模块已授权用例在持有 batch/config/item 锁后调用；不暴露 HTTP/Worker
入口，不代替动作权限、范围、摘要校验和业务写入，也不直接修改任何记录。
"""

from collections import Counter
from re import fullmatch

from ninja.errors import HttpError

from modules.integration.models import IntegrationSyncBatch, IntegrationSyncItem

_BATCH_TRANSITIONS = {
    "PENDING": {"READING", "FAILED", "CANCELLED"},
    "READING": {"PREVIEW", "FAILED", "CANCELLED"},
    "PREVIEW": {"CONFIRMED", "CANCELLED"},
    "CONFIRMED": {"RUNNING", "CANCELLED"},
    "RUNNING": {"SUCCEEDED", "PARTIAL_FAILED", "FAILED", "CANCELLED"},
    "PARTIAL_FAILED": {"RUNNING", "SUCCEEDED", "CANCELLED"},
    "FAILED": {"READING", "RUNNING", "SUCCEEDED", "CANCELLED"},
    "SUCCEEDED": set(),
    "CANCELLED": set(),
}

_ITEM_TRANSITIONS = {
    "PENDING": {"CONFLICT", "READY", "SKIPPED"},
    "CONFLICT": {"READY", "SKIPPED"},
    "READY": {"PROCESSING", "SKIPPED"},
    "PROCESSING": {"SUCCEEDED", "FAILED", "UNKNOWN_RESULT"},
    "FAILED": {"READY"},
    "UNKNOWN_RESULT": {"SUCCEEDED", "FAILED"},
    "SUCCEEDED": set(),
    "SKIPPED": set(),
}


def _require_version(row, expected_version):
    if type(expected_version) is not int or expected_version < 1 or row.version != expected_version:
        raise HttpError(409, "同步记录版本已变化或参数无效")


def validate_batch_transition(
    batch: IntegrationSyncBatch,
    target: str,
    *,
    expected_version: int,
) -> None:
    _require_version(batch, expected_version)
    if batch.schema_version != 2 or target not in _BATCH_TRANSITIONS.get(batch.status, set()):
        raise HttpError(409, "不允许的同步批次状态变化")
    counts = Counter(batch.sync_items.values_list("status", flat=True))
    states = set(counts)
    if target == "CONFIRMED" and (
        fullmatch(r"[0-9a-f]{64}", batch.preview_digest) is None
        or not counts["READY"]
        or not states <= {"READY", "SKIPPED"}
    ):
        raise HttpError(409, "无可处理项、存在未解决冲突或缺少预览摘要")
    if target == "RUNNING" and (
        not counts["READY"] or not states <= {"READY", "SKIPPED", "SUCCEEDED"}
    ):
        raise HttpError(409, "没有经重新校验的可处理明细")
    if target == "SUCCEEDED" and (
        not counts["SUCCEEDED"] or not states <= {"SUCCEEDED", "SKIPPED"}
    ):
        raise HttpError(409, "批次没有实际成功项或仍有未完成明细")
    if target == "PARTIAL_FAILED" and (
        not counts["SUCCEEDED"]
        or not (counts["FAILED"] or counts["UNKNOWN_RESULT"])
        or not states <= {"SUCCEEDED", "SKIPPED", "FAILED", "UNKNOWN_RESULT"}
    ):
        raise HttpError(409, "部分失败要求成功和失败项均存在且无处理中明细")
    if (
        target == "FAILED"
        and batch.status == "RUNNING"
        and (
            not (counts["FAILED"] or counts["UNKNOWN_RESULT"])
            or not states <= {"FAILED", "SKIPPED", "UNKNOWN_RESULT"}
        )
    ):
        raise HttpError(409, "处理失败状态与实际明细不一致")
    if target == "READING" and batch.status == "FAILED" and counts:
        raise HttpError(409, "已有处理明细的失败批次不能重新读取覆盖")


def validate_item_transition(
    item: IntegrationSyncItem,
    target: str,
    *,
    expected_version: int,
) -> None:
    _require_version(item, expected_version)
    if item.batch.schema_version != 2 or target not in _ITEM_TRANSITIONS.get(item.status, set()):
        raise HttpError(409, "不允许的同步明细状态变化")
    if item.status in {"PENDING", "CONFLICT"}:
        allowed_batches = {"READING", "PREVIEW"}
    elif item.status == "READY" and target == "SKIPPED":
        allowed_batches = {"PREVIEW"}
    elif item.status in {"FAILED", "UNKNOWN_RESULT"}:
        allowed_batches = {"RUNNING", "FAILED", "PARTIAL_FAILED"}
    else:
        allowed_batches = {"RUNNING"}
    if item.batch.status not in allowed_batches:
        raise HttpError(409, "批次状态不允许处理该明细")
