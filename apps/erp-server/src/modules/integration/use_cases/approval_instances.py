"""飞书审批实例适配，通过审批公开服务分发。"""

from django.db import transaction

from modules.approval import services as approval_services
from modules.integration.feishu.approval_detail_parser import parse_approval_instance
from modules.integration.feishu.field_mapper import normalize_approval
from modules.integration.feishu.identity_resolver import default_fetch_contact, resolve_employee_no
from modules.integration.models import IntegrationInboxEvent


@transaction.atomic
def normalize_approval_instance(
    instance_payload: dict, fetch_contact=None
) -> IntegrationInboxEvent:
    """解析审批实例、按通讯录工号解析身份，并保存标准化结果。"""
    parsed = parse_approval_instance(instance_payload)
    parsed["employee_no"] = resolve_employee_no(
        parsed["employee_identity"],
        fetch_contact or default_fetch_contact,
    )
    event, _ = IntegrationInboxEvent.objects.get_or_create(
        event_id=f"approval-instance:{parsed['instance_code']}",
        defaults={"status": "NORMALIZED", "event_type": "approval_instance", "details": parsed},
    )
    return event


def apply_feishu_approval_instance(instance_payload: dict, fetch_contact=None):
    """标准化审批后，仅对已通过实例分发到 HR 服务。"""
    event = normalize_approval_instance(instance_payload, fetch_contact)
    if str(event.details.get("status", "")).upper() != "APPROVED":
        return event

    approval_services.process_approval(normalize_approval(event.details))
    return event
