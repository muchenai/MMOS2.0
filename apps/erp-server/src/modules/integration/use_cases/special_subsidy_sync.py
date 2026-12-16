"""飞书「专项补贴/奖金申请通道」只读同步用例（供 payroll 闭环二经 integration.services 调用）。

全部外部飞书 HTTP 请求严格在无数据库事务锁上下文执行。
"""

from __future__ import annotations

from datetime import datetime

from ..feishu.special_subsidy_client import (
    FeishuSpecialSubsidyClient,
    SpecialSubsidyApprovalInstance,
    SpecialSubsidyReadError,
    configured_special_subsidy_approval_codes,
)


def fetch_special_subsidy_approvals(
    *,
    start_time: datetime,
    end_time: datetime,
    approval_codes: tuple[str, ...] | list[str] | None = None,
    transport=None,
) -> list[dict]:
    """在事务外拉取飞书专项补贴审批实例并转为纯字典列表，供薪资闭环二入库处理。"""
    codes = (
        tuple(str(c).strip() for c in approval_codes if str(c).strip())
        if approval_codes is not None
        else configured_special_subsidy_approval_codes()
    )
    client = FeishuSpecialSubsidyClient(transport=transport)
    instances: list[SpecialSubsidyApprovalInstance] = client.list_and_fetch_instances(
        codes, start_time=start_time, end_time=end_time
    )
    return [
        {
            "approval_code": inst.approval_code,
            "instance_code": inst.instance_code,
            "serial_number": inst.serial_number,
            "feishu_status": inst.feishu_status,
            "reverted": inst.reverted,
            "initiator_open_id": inst.initiator_open_id,
            "approved_at": inst.approved_at,
            "reason": inst.reason,
            "application_type": inst.application_type,
            "subsidy_kind": inst.subsidy_kind,
            "first_payout_month": inst.first_payout_month,
            "last_payout_month": inst.last_payout_month,
            "attachments": list(inst.attachments),
            "items": [
                {
                    "detail_index": item.detail_index,
                    "beneficiary_index": item.beneficiary_index,
                    "open_id": item.open_id,
                    "user_id": item.user_id,
                    "employee_no_hint": item.employee_no_hint,
                    "amount": item.amount,
                    "remark": item.remark,
                }
                for item in inst.items
            ],
        }
        for inst in instances
    ]


__all__ = [
    "SpecialSubsidyReadError",
    "configured_special_subsidy_approval_codes",
    "fetch_special_subsidy_approvals",
]
