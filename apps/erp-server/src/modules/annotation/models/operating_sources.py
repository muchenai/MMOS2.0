"""Explicit local operating sources; absent rows never imply zero or holidays."""

from django.db import models

from ..pricing import PricingMethod


class OperatingExternalRate(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    person_type = models.CharField(max_length=32)
    pricing_method = models.CharField(
        max_length=16, choices=[(v.value, v.value) for v in PricingMethod]
    )
    effective_from = models.DateField()
    unit_rate = models.DecimalField(max_digits=24, decimal_places=6)
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "operating_external_rate"
        constraints = [
            models.UniqueConstraint(
                fields=["project", "person_type", "pricing_method", "effective_from"],
                name="op_rate_effective_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(unit_rate__gte=0), name="op_rate_nonnegative"
            ),
        ]

    def __str__(self):
        return f"OperatingExternalRate:{self.pk}"


class OperatingCustomerMonthDays(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    month = models.DateField()
    required_days = models.DecimalField(max_digits=24, decimal_places=6)
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "operating_customer_month_days"
        constraints = [
            models.UniqueConstraint(fields=["project", "month"], name="op_customer_month_uq"),
            models.CheckConstraint(
                condition=models.Q(required_days__gt=0), name="op_customer_days_positive"
            ),
            models.CheckConstraint(
                condition=models.Q(month__day=1), name="op_customer_month_first"
            ),
        ]

    def __str__(self):
        return f"OperatingCustomerMonthDays:{self.pk}"


class OperatingSourceMapping(models.Model):
    project = models.OneToOneField("annotation.Project", on_delete=models.PROTECT)
    logical_source_id = models.CharField(max_length=64)
    source_version = models.PositiveIntegerField()
    quantity_unit = models.CharField(
        max_length=8,
        blank=True,
        choices=[(value, value) for value in ("件", "小时", "人天", "人月")],
    )
    qc_passed_field = models.CharField(max_length=255, blank=True)
    external_person_type_field = models.CharField(max_length=255, blank=True)
    calendar_company = models.ForeignKey(
        "organization.Organization", null=True, blank=True, on_delete=models.PROTECT
    )
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "operating_source_mapping"

    def __str__(self):
        return f"OperatingSourceMapping:{self.pk}"
