"""入职异常提醒的本地投递队列与渠道回执。"""

from django.db import models


class OnboardingAnomalyDispatch(models.Model):
    """One idempotent delivery record for an anomaly and its recipient."""

    class Channel(models.TextChoices):
        INTERNAL_TODO = "INTERNAL_TODO", "MMOS待办"

    class State(models.TextChoices):
        QUEUED = "QUEUED", "待发送"
        SENT = "SENT", "已发送"
        FAILED = "FAILED", "发送失败"
        BLOCKED = "BLOCKED", "接收人不可用"
        NOT_REQUIRED = "NOT_REQUIRED", "无需发送"

    anomaly = models.ForeignKey(
        "hr.OnboardingAnomaly",
        on_delete=models.PROTECT,
        related_name="dispatches",
    )
    channel = models.CharField(max_length=24, choices=Channel.choices)
    recipient_key = models.CharField(max_length=128)
    recipient_user = models.ForeignKey(
        "iam.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="onboarding_anomaly_dispatches",
    )
    state = models.CharField(max_length=16, choices=State.choices, default=State.QUEUED)
    attempt_count = models.PositiveIntegerField(default=0)
    queued_at = models.DateTimeField(auto_now_add=True)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    provider_reference = models.CharField(max_length=256, blank=True)
    failure_reason = models.CharField(max_length=300, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["anomaly", "channel", "recipient_key"],
                name="hr_onboarding_anomaly_dispatch_uq",
            )
        ]
        indexes = [
            models.Index(fields=["state", "channel"], name="hr_onboard_dispatch_state_idx"),
            models.Index(fields=["recipient_user", "state"], name="hr_onboard_dispatch_user_idx"),
        ]

    def __str__(self):
        return f"OnboardingAnomalyDispatch:{self.pk}"
