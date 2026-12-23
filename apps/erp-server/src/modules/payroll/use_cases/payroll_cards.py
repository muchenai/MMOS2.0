"""员工唯一当前发薪卡查询、双入口原子切换与不可变变更日志。

双入口：
- 个人薪资档案详情（`PAYROLL_PROFILE`）
- 人员主库详情 → 银行资料（`PERSON_BANK_TAB`）
均通过本服务校验 `payroll.change_payroll_bank_card` 并经由 `modules.hr.services` 原子落库。
"""

from __future__ import annotations

import re

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.hr.models import Person
from modules.hr.services import (
    person_payroll_bank_cards,
    switch_person_payroll_bank_card,
)
from modules.iam.services import attach_user_names

from ..models import PayrollCardChangeLog
from .payroll_access import (
    PERM_CHANGE_BANK_CARD,
    PERM_VIEW_PROFILES,
    has_payroll_permission,
    require_any_payroll_permission,
    require_payroll_permission,
)
from .payroll_audit import record_payroll_sensitive_audit


def _serialize_card_log(row: PayrollCardChangeLog) -> dict:
    return {
        "id": row.pk,
        "person_id": row.person_id,
        "action": row.action,
        "from_account_id": row.from_account_id,
        "from_bank_name": row.from_bank_name,
        "from_last4": row.from_last4,
        "to_account_id": row.to_account_id,
        "to_bank_name": row.to_bank_name,
        "to_last4": row.to_last4,
        "effective_at": row.effective_at.isoformat(),
        "reason": row.reason,
        "approval_ref": row.approval_ref,
        "entrypoint": row.entrypoint,
        "actor_name": getattr(row, "actor_name", None),
        "created_at": row.created_at.isoformat(),
    }


def person_payroll_card_overview(actor, person_id: int) -> dict:
    require_any_payroll_permission(actor, PERM_VIEW_PROFILES, PERM_CHANGE_BANK_CARD)
    get_object_or_404(Person.objects.only("pk"), pk=person_id)
    cards = person_payroll_bank_cards(person_id)
    current = next((item for item in cards if item["is_payroll_card"]), None)
    logs = list(
        PayrollCardChangeLog.objects.filter(person_id=person_id).order_by("-effective_at", "-pk")[
            :50
        ]
    )
    attach_user_names(logs, id_field="actor_id", name_field="actor_name")
    return {
        "person_id": person_id,
        "can_change": has_payroll_permission(actor, PERM_CHANGE_BANK_CARD),
        "current_card": current,
        "cards": cards,
        "change_logs": [_serialize_card_log(row) for row in logs],
    }


_BANK_NAME_ALLOWED_RE = re.compile(r"^[\u4e00-\u9fffA-Za-z0-9\s()（）·\-&]+$")
_BANK_NAME_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def validate_bank_name(bank_name: str | None) -> str:
    """校验银行名称，拦截纯英文/乱码/非法符号，要求至少包含 2 个中文汉字。"""
    clean = (bank_name or "").strip()
    if not clean:
        raise HttpError(422, "请填写开户银行名称（如：招商银行）")
    if len(_BANK_NAME_CJK_RE.findall(clean)) < 2 or not _BANK_NAME_ALLOWED_RE.fullmatch(clean):
        raise HttpError(
            422,
            "开户银行名称格式无效，请输入包含至少 2 个中文汉字的规范银行名称（如：招商银行）",
        )
    return clean


@transaction.atomic
@sensitive_variables()
def switch_payroll_card(
    actor,
    person_id: int,
    *,
    target_account_id: int | None = None,
    bank_name: str | None = None,
    branch_name: str = "",
    account_number: str | None = None,
    reason: str,
    approval_ref: str = "",
    entrypoint: str = PayrollCardChangeLog.Entrypoint.PAYROLL_PROFILE,
) -> dict:
    user = require_payroll_permission(actor, PERM_CHANGE_BANK_CARD)
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise HttpError(422, "变更发薪卡必须填写变更原因")
    if target_account_id is None or bank_name is not None:
        bank_name = validate_bank_name(bank_name)
    if entrypoint not in {
        PayrollCardChangeLog.Entrypoint.PAYROLL_PROFILE,
        PayrollCardChangeLog.Entrypoint.PERSON_BANK_TAB,
    }:
        entrypoint = PayrollCardChangeLog.Entrypoint.PAYROLL_PROFILE

    result = switch_person_payroll_bank_card(
        person_id,
        target_account_id=target_account_id,
        bank_name=bank_name,
        branch_name=branch_name,
        account_number=account_number,
        source_reference=approval_ref,
    )
    from .monthly_adjustments import withdraw_person_calculated_drafts

    withdraw_person_calculated_drafts(person_id)
    before = result["before"] or {}
    after = result["after"]
    now = timezone.now()
    change_log = PayrollCardChangeLog.objects.create(
        person_id=person_id,
        action=PayrollCardChangeLog.Action.SWITCH,
        from_account_id=before.get("account_id"),
        from_bank_name=before.get("bank_name") or "",
        from_last4=before.get("last4") or "",
        to_account_id=after["account_id"],
        to_bank_name=after.get("bank_name") or "",
        to_last4=after.get("last4") or "",
        effective_at=now,
        reason=clean_reason[:500],
        approval_ref=(approval_ref or "").strip()[:128],
        entrypoint=entrypoint,
        actor=user,
    )
    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_bank_card.switched",
        object_type="payroll_bank_card",
        object_id=after["account_id"],
        person_id=person_id,
        reason=clean_reason,
        detail={
            "entrypoint": entrypoint,
            "approval_ref": (approval_ref or "").strip(),
            "from_account_id": before.get("account_id"),
            "from_bank_name": before.get("bank_name"),
            "from_last4": before.get("last4"),
            "to_account_id": after["account_id"],
            "to_bank_name": after.get("bank_name"),
            "to_last4": after.get("last4"),
            "change_log_id": change_log.pk,
        },
        public_action="payroll_bank_card.switched",
        public_object_type="payroll_bank_card",
        public_after={
            "person_id": person_id,
            "from_account_id": before.get("account_id"),
            "to_account_id": after["account_id"],
            "entrypoint": entrypoint,
            "change_log_id": change_log.pk,
        },
    )
    attach_user_names([change_log], id_field="actor_id", name_field="actor_name")
    return {
        "person_id": person_id,
        "current_card": after,
        "cards": person_payroll_bank_cards(person_id),
        "change_log": _serialize_card_log(change_log),
    }


def get_payroll_card_switch_receipt(actor, person_id: int, change_log_id: int) -> dict:
    """供 CLI 幂等重放读取脱敏发薪卡切换回执，绝不在结果引用中存储完整卡号快照。"""
    require_payroll_permission(actor, PERM_CHANGE_BANK_CARD)
    change_log = get_object_or_404(PayrollCardChangeLog, pk=change_log_id, person_id=person_id)
    attach_user_names([change_log], id_field="actor_id", name_field="actor_name")
    cards = person_payroll_bank_cards(person_id)
    current = next((item for item in cards if item["is_payroll_card"]), None)
    return {
        "person_id": person_id,
        "current_card": current,
        "cards": cards,
        "change_log": _serialize_card_log(change_log),
    }
