from django.db import models


class OnboardingAnomaly(models.Model):
    """Persistent, idempotent follow-up item for an onboarding case."""

    class Kind(models.TextChoices):
        INTENT_UNCONFIRMED = "INTENT_UNCONFIRMED", "入职意愿待确认"
        ACCOUNT_UNACTIVATED = "ACCOUNT_UNACTIVATED", "企业账号未激活"
        CONTRACT_UNSIGNED = "CONTRACT_UNSIGNED", "合同未签"
        MATERIAL_INCOMPLETE = "MATERIAL_INCOMPLETE", "入职资料不全"

    class State(models.TextChoices):
        OPEN = "OPEN", "待处理"
        NEEDS_REVIEW = "NEEDS_REVIEW", "待核对"
        RESOLVED = "RESOLVED", "已解决"

    class RecipientRole(models.TextChoices):
        PROJECT_MANAGER = "PROJECT_MANAGER", "项目经理"
        DEPARTMENT_MANAGER = "DEPARTMENT_MANAGER", "部门经理"
        HR = "HR", "人事"

    onboarding = models.ForeignKey(
        "hr.PendingOnboarding",
        on_delete=models.PROTECT,
        related_name="anomalies",
    )
    kind = models.CharField(max_length=32, choices=Kind)
    state = models.CharField(max_length=16, choices=State, default=State.NEEDS_REVIEW)
    recipient_role = models.CharField(max_length=24, choices=RecipientRole)
    recipient_key = models.CharField(max_length=128)
    recipient_user = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.PROTECT)
    reminder_date = models.DateField()
    priority = models.BooleanField(default=False)
    reason = models.CharField(max_length=300, blank=True)
    handoff_basis = models.CharField(max_length=128, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    evaluated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["onboarding", "kind", "recipient_key", "reminder_date"],
                name="hr_onboarding_anomaly_idempotency",
            )
        ]
        indexes = [
            models.Index(fields=["onboarding", "state"]),
            models.Index(fields=["reminder_date", "state"]),
        ]

    def __str__(self):
        return f"OnboardingAnomaly:{self.pk}"
