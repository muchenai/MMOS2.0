"""旧原始 dict 审批入口退役；不能以自报 verified 制造可信 Inbox。"""

from ninja.errors import HttpError


def ingest_feishu_approval_event(payload: dict):
    raise HttpError(503, "原始审批载荷不能直接入库，需验签后的受限接入")


def mark_approval_event_processing(event_id: int) -> None:
    raise HttpError(503, "占位审批任务已停用，需可信事件及实例详情闭环")
