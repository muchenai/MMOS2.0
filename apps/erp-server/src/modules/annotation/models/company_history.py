"""Append-only reviewed provenance; original approval and financial facts remain untouched."""

from django.db import models

from .acceptance_groups import ImmutableApprovalFact


class CompanyHistoricalReview(ImmutableApprovalFact):
    batch_key = models.CharField(max_length=128)
    item_key = models.CharField(max_length=128)
    manifest_digest = models.CharField(max_length=64)
    source_model = models.CharField(max_length=64)
    source_id = models.PositiveBigIntegerField()
    source_snapshot = models.JSONField(default=dict)
    target_customer = models.ForeignKey("Customer", null=True, on_delete=models.PROTECT)
    target_company = models.ForeignKey("CustomerCompany", null=True, on_delete=models.PROTECT)
    evidence = models.JSONField(default=list)
    reviewer = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    executor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    reviewed_at = models.DateTimeField()
    executed_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=16)
    reason = models.CharField(max_length=64, blank=True)
    result = models.JSONField(default=dict)

    class Meta:
        permissions = [("reconcile_customer_companies", "人工核对历史客户公司主体归属")]
        indexes = [models.Index(fields=["batch_key", "item_key"], name="company_review_batch_idx")]


class CompanyHistoricalAttribution(ImmutableApprovalFact):
    source_model = models.CharField(max_length=64)
    source_id = models.PositiveBigIntegerField()
    company = models.ForeignKey("CustomerCompany", on_delete=models.PROTECT)
    company_snapshot = models.JSONField()
    review = models.OneToOneField(CompanyHistoricalReview, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source_model", "source_id"], name="company_history_source_uq"
            )
        ]


class CustomerSourceAlias(ImmutableApprovalFact):
    source = models.OneToOneField("Customer", on_delete=models.PROTECT, related_name="source_alias")
    canonical = models.ForeignKey(
        "Customer", on_delete=models.PROTECT, related_name="historical_aliases"
    )
    review = models.OneToOneField(CompanyHistoricalReview, on_delete=models.PROTECT)
