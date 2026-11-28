"""人事培训与入职待办的责任交接记录。"""

from django.db import models


class OnboardingHandoff(models.Model):
    """A durable, idempotent handoff for one unfinished onboarding item."""

    class ItemKind(models.TextChoices):
        TRAINING = "TRAINING", "培训评定"
        ANOMALY = "ANOMALY", "入职异常"

    class Trigger(models.TextChoices):
        RESPONSIBLE_CHANGED = "RESPONSIBLE_CHANGED", "负责人变更"
        PROJECT_ENDED = "PROJECT_ENDED", "项目结束"

    class State(models.TextChoices):
        OPEN = "OPEN", "待处理"
        NEEDS_REVIEW = "NEEDS_REVIEW", "待核对"
        RESOLVED = "RESOLVED", "已解决"

    class RecipientRole(models.TextChoices):
        PROJECT_MANAGER = "PROJECT_MANAGER", "项目负责人"
        HR = "HR", "人事"

    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    candidate = models.ForeignKey("hr.Candidate", on_delete=models.PROTECT)
    onboarding = models.ForeignKey(
        "hr.PendingOnboarding", null=True, blank=True, on_delete=models.PROTECT
    )
    item_kind = models.CharField(max_length=16, choices=ItemKind.choices)
    anomaly = models.ForeignKey(
        "hr.OnboardingAnomaly", null=True, blank=True, on_delete=models.PROTECT
    )
    trigger = models.CharField(max_length=24, choices=Trigger.choices)
    trigger_key = models.CharField(max_length=160)
    original_recipient_key = models.CharField(max_length=128, blank=True)
    original_recipient_user = models.ForeignKey(
        "iam.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="onboarding_handoff_originals",
    )
    recipient_role = models.CharField(max_length=24, choices=RecipientRole.choices)
    recipient_key = models.CharField(max_length=128)
    recipient_user = models.ForeignKey(
        "iam.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="onboarding_handoff_recipients",
    )
    state = models.CharField(max_length=16, choices=State.choices, default=State.NEEDS_REVIEW)
    reason = models.CharField(max_length=300, blank=True)
    handoff_basis = models.CharField(max_length=128)
    handed_off_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["onboarding", "item_kind", "trigger_key"],
                name="hr_onboarding_handoff_idempotency",
            ),
            models.UniqueConstraint(
                fields=["candidate", "item_kind", "trigger_key"],
                condition=models.Q(onboarding__isnull=True),
                name="hr_training_handoff_without_case_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(onboarding__isnull=False) | models.Q(item_kind="TRAINING"),
                name="hr_handoff_case_or_training",
            ),
        ]
        indexes = [
            models.Index(fields=["project", "state"]),
            models.Index(fields=["onboarding", "state"]),
        ]

    def __str__(self):
        return f"OnboardingHandoff:{self.pk}"
