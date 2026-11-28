"""Resolve recipients with the sending application's verified person mapping."""

from django.conf import settings
from django.db.models import F

from ..feishu.apps import business_app
from ..feishu.bot_client import FeishuBotClient
from ..feishu.oauth_client import FeishuError
from ..models import FeishuPersonMapping


def send_training_notification(*, kind, person_id, text, message_key, transport=None):
    if not getattr(settings, "FEISHU_TRAINING_NOTIFICATIONS_ENABLED", False):
        raise ValueError("training_notifications_disabled")
    try:
        app = business_app("hr").require_credentials()
        client = FeishuBotClient("hr", transport=transport)
        if kind == "recruitment":
            chat = getattr(settings, "FEISHU_TRAINING_RECRUITMENT_CHAT_ID", "")
            if not chat or not chat.startswith("oc_"):
                raise ValueError("training_chat_unconfigured")
            return client.send_text(chat, text, message_key=message_key, receive_id_type="chat_id")
        if kind != "assessment" or not person_id:
            raise ValueError("training_recipient_unverified")
        ids = list(
            FeishuPersonMapping.objects.filter(
                app_id=app.app_id,
                tenant__tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
                person_id=person_id,
                person__status="ACTIVE",
                employee_no_snapshot=F("person__employee_no"),
            )
            .exclude(employee_no_snapshot="")
            .values_list("user_id", flat=True)[:2]
        )
        if len(ids) != 1 or not ids[0]:
            raise ValueError("training_recipient_unverified")
        return client.send_text(ids[0], text, message_key=message_key)
    except FeishuError:
        raise ValueError("training_notification_unavailable") from None
