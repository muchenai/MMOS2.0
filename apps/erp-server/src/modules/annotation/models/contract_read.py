"""Whitelisted contract projection, distinct from historical JSON records."""

from django.db import models


class ContractReadRecord(models.Model):
    company = models.ForeignKey("organization.Organization", on_delete=models.PROTECT)
    source = models.ForeignKey("integration.ContractSource", on_delete=models.PROTECT)
    source_record_id = models.CharField(max_length=256)
    generation = models.PositiveBigIntegerField()
    mapping_version = models.PositiveIntegerField()
    version = models.PositiveIntegerField(default=1)
    snapshot = models.JSONField(default=dict)
    field_status = models.JSONField(default=dict)
    number = models.CharField(max_length=1024, blank=True, default="", db_index=True)
    name = models.CharField(max_length=1024, blank=True, default="", db_index=True)
    contract_type = models.CharField(max_length=1024, blank=True, default="", db_index=True)
    status = models.CharField(max_length=1024, blank=True, default="", db_index=True)
    party_a = models.CharField(max_length=1024, blank=True, default="", db_index=True)
    party_b = models.CharField(max_length=1024, blank=True, default="", db_index=True)
    owner = models.CharField(max_length=1024, blank=True, default="", db_index=True)
    signing_date = models.DateField(null=True, blank=True, db_index=True)
    start_date = models.DateField(null=True, blank=True, db_index=True)
    end_date = models.DateField(null=True, blank=True, db_index=True)
    procurement_date = models.DateField(null=True, blank=True, db_index=True)
    amount = models.DecimalField(
        max_digits=36, decimal_places=12, null=True, blank=True, db_index=True
    )
    source_created_at = models.DateTimeField(null=True, blank=True)
    source_updated_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField()
    last_success_at = models.DateTimeField()
    missing_from_scan = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        permissions = [("view_contracts", "查看合同")]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "source", "source_record_id"], name="contract_read_identity_uq"
            )
        ]

    def __str__(self):
        return f"ContractReadRecord:{self.pk}"
