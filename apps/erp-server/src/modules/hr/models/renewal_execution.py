from django.db import models


class RenewalSigningAttempt(models.Model):
    renewal = models.ForeignKey(
        "hr.ContractRenewal", on_delete=models.PROTECT, related_name="signing_attempts"
    )
    round_no = models.PositiveIntegerField()
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    contract = models.OneToOneField("hr.EmploymentContract", on_delete=models.PROTECT, null=True)
    reference = models.CharField(max_length=128, unique=True)
    task_id = models.CharField(max_length=128, null=True, unique=True)
    state = models.CharField(max_length=24, default="READY")
    snapshot = models.JSONField(default=dict)
    issue = models.CharField(max_length=128, blank=True)
    attempt_count = models.PositiveIntegerField(default=0)
    next_check_at = models.DateTimeField(null=True)
    lease = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["renewal", "round_no"], name="hr_renewal_signing_round_uq"
            )
        ]
        indexes = [
            models.Index(fields=["state", "next_check_at"], name="hr_renewal_signing_due_idx")
        ]

    def __str__(self):
        return f"RenewalSigningAttempt:{self.pk}"


class RenewalNotification(models.Model):
    renewal = models.ForeignKey(
        "hr.ContractRenewal", on_delete=models.PROTECT, related_name="notifications"
    )
    round_no = models.PositiveIntegerField()
    event_key = models.CharField(max_length=200)
    recipient = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    recipient_role = models.CharField(max_length=24)
    reasons = models.JSONField(default=list)
    state = models.CharField(max_length=24, default="QUEUED")
    scheduled_for = models.DateTimeField()
    sent_at = models.DateTimeField(null=True)
    message_id = models.CharField(max_length=128, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    delivery_history = models.JSONField(default=list)
    issue = models.CharField(max_length=128, blank=True)
    lease_until = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["renewal", "round_no", "event_key", "recipient"],
                name="hr_renewal_notice_recipient_uq",
            )
        ]
        indexes = [
            models.Index(fields=["state", "scheduled_for"], name="hr_renewal_notice_due_idx")
        ]

    def __str__(self):
        return f"RenewalNotification:{self.pk}"
