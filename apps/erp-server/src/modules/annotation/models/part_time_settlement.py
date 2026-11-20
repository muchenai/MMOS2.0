"""Original settlement evidence. Identity values are always purpose-encrypted."""

from django.conf import settings
from django.db import models


class PartTimeSettlementImport(models.Model):
    attachment = models.OneToOneField(
        "integration.PartTimeAttachmentArchive", on_delete=models.PROTECT
    )
    generation = models.PositiveIntegerField()
    state = models.CharField(max_length=24, default="PENDING")
    identity_scan_complete = models.BooleanField(default=False)
    issues = models.JSONField(default=list)
    detail_total = models.DecimalField(max_digits=20, decimal_places=2, null=True)
    error_code = models.CharField(max_length=64, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    parse_lease = models.UUIDField(null=True)
    parse_lease_until = models.DateTimeField(null=True)
    match_state = models.CharField(max_length=24, default="PENDING")
    match_attempts = models.PositiveIntegerField(default=0)
    match_error_code = models.CharField(max_length=64, blank=True)
    match_lease = models.UUIDField(null=True)
    match_lease_until = models.DateTimeField(null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        permissions = [
            ("view_part_time_settlements_all", "查看全部兼职付款"),
            ("reveal_part_time_identity", "查看兼职完整证件"),
            ("link_part_time_settlement_person", "关联兼职付款人员"),
        ]

    def __str__(self):
        return f"Settlement import {self.pk}"


class PartTimeSettlementLine(models.Model):
    import_batch = models.ForeignKey(
        PartTimeSettlementImport, on_delete=models.PROTECT, related_name="lines"
    )
    sheet_name = models.CharField(max_length=128)
    row_number = models.PositiveIntegerField()
    name = models.CharField(max_length=128)
    identity_ciphertext = models.TextField()
    identity_key_version = models.CharField(max_length=64)
    identity_digest = models.CharField(max_length=64, db_index=True)
    identity_mask = models.CharField(max_length=32)
    amount = models.DecimalField(max_digits=20, decimal_places=2, null=True)
    remark = models.TextField(blank=True)
    subject = models.ForeignKey(
        "annotation.ExternalWorkSubject", null=True, on_delete=models.PROTECT
    )
    match_status = models.CharField(max_length=24, default="PENDING")
    version = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["import_batch", "sheet_name", "row_number"],
                name="annotation_pt_source_row_uq",
            )
        ]

    def __str__(self):
        return f"Settlement row {self.pk}"


class PartTimeIdentity(models.Model):
    subject = models.OneToOneField(
        "annotation.ExternalWorkSubject",
        on_delete=models.PROTECT,
        related_name="settlement_identity",
    )
    identity_ciphertext = models.TextField()
    identity_key_version = models.CharField(max_length=64)
    identity_digest = models.CharField(max_length=64, unique=True)
    identity_mask = models.CharField(max_length=32)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Protected identity {self.pk}"


class PartTimeIdentityLink(models.Model):
    line = models.ForeignKey(PartTimeSettlementLine, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=128)
    subject = models.ForeignKey("annotation.ExternalWorkSubject", on_delete=models.PROTECT)
    request_hash = models.CharField(max_length=64)
    confirmation_ciphertext = models.TextField(default="", blank=True)
    confirmation_key_version = models.CharField(max_length=64, default="", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="annotation_pt_link_idem_uq"
            )
        ]

    def __str__(self):
        return f"Settlement identity link {self.pk}"


class PartTimeApprovalCost(models.Model):
    """One immutable approved amount per source approval, independent of cash/output."""

    record = models.OneToOneField("integration.FinanceApprovalRecord", on_delete=models.PROTECT)
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=20, decimal_places=2)
    currency = models.CharField(max_length=16)
    cost_date = models.DateField(null=True)
    generation = models.PositiveIntegerField()
    source_identity = models.JSONField()
    source_digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Approval cost {self.pk}"


class PartTimeApprovalCostProcessing(models.Model):
    record = models.OneToOneField("integration.FinanceApprovalRecord", on_delete=models.PROTECT)
    generation = models.PositiveIntegerField()
    state = models.CharField(max_length=24, default="PENDING")
    error_code = models.CharField(max_length=64, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    lease = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Approval cost processing {self.pk}"
