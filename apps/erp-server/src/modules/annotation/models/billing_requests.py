"""Immutable source snapshots for the later finance handover."""

from django.db import models

from .acceptance import AcceptanceBatch, AcceptanceEvent


class AcceptanceBillingRequest(models.Model):
    company = models.ForeignKey(
        "annotation.CustomerCompany", null=True, blank=True, on_delete=models.PROTECT
    )
    company_snapshot = models.JSONField(default=dict, blank=True)

    batch = models.OneToOneField(
        AcceptanceBatch, on_delete=models.PROTECT, related_name="billing_request"
    )
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    customer = models.ForeignKey("annotation.Customer", on_delete=models.PROTECT)
    pm = models.ForeignKey("hr.Person", on_delete=models.PROTECT)
    project_code = models.CharField(max_length=64)
    project_name = models.CharField(max_length=200)
    customer_name = models.CharField(max_length=200)
    # Billing identity captured from the customer when the request is handed to finance.
    # Editing the customer afterwards must not rewrite an already issued invoice.
    customer_full_name = models.CharField(max_length=200, blank=True, default="")
    taxpayer_id = models.CharField(max_length=64, blank=True, default="")
    invoice_project_name = models.CharField(max_length=200, blank=True, default="")
    tax_classification_code = models.CharField(max_length=64, blank=True, default="")
    pm_name = models.CharField(max_length=200)
    acceptance_no = models.CharField(max_length=10)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    current_target_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True)
    is_final = models.BooleanField(default=False)
    period_start = models.DateField(null=True, blank=True)
    period_end = models.DateField(null=True, blank=True)
    approved_at = models.DateTimeField()
    evidence_file = models.ForeignKey(
        "integration.FileObject", null=True, blank=True, on_delete=models.PROTECT
    )
    source_event = models.ForeignKey(AcceptanceEvent, on_delete=models.PROTECT)
    status = models.CharField(
        max_length=16, choices=[("PENDING", "待处理"), ("COMPLETED", "已完成")], default="PENDING"
    )
    created_by = models.ForeignKey(
        "iam.User", on_delete=models.PROTECT, related_name="created_billing_requests"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    completed_by = models.ForeignKey(
        "iam.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="completed_billing_requests",
    )
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "acceptance_billing_request"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gte=0), name="billing_request_amount_nonnegative"
            )
        ]

    def __str__(self):
        return f"AcceptanceBillingRequest:{self.pk}"
