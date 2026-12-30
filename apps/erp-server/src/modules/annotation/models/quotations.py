"""Additive quotation structure; historical JSON rows remain explicitly legacy."""

from django.db import models

from ..pricing import PricingMethod
from .acceptance import ImmutableAcceptanceEvents


class ProjectQuote(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    project = models.ForeignKey(
        "annotation.Project", null=True, blank=True, on_delete=models.PROTECT
    )
    source = models.CharField(
        max_length=32,
        default="ORDINARY",
        choices=[
            ("ORDINARY", "普通报价"),
            ("INITIATION", "主项目立项报价"),
            ("SUBPROJECT", "子项目立项报价"),
            ("HISTORICAL_IMPORT", "历史导入报价"),
            ("SUPPLEMENTARY", "补充报价"),
        ],
    )
    is_deferred_completion = models.BooleanField(default=False)
    manual_closure = models.ForeignKey(
        "annotation.ProjectManualClosure", null=True, blank=True, on_delete=models.PROTECT
    )
    source_application = models.OneToOneField(
        "annotation.ProjectInitiationRequest",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="confirmed_quote",
    )
    trial_result_revision = models.ForeignKey(
        "annotation.ProjectTrialResultRevision", null=True, blank=True, on_delete=models.PROTECT
    )
    round = models.PositiveIntegerField(null=True, blank=True)
    pricing_method = models.CharField(
        max_length=200, choices=[(value.value, value.value) for value in PricingMethod], blank=True
    )
    unit_price = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    # 当次提交的报价人效（件/人/小时）；修改报价不改它，项目当前值见 Project.quoted_efficiency。
    quoted_efficiency = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    currency = models.CharField(max_length=3, default="CNY")
    project_plan = models.TextField(blank=True)
    theoretical_output = models.TextField(blank=True)
    profit_file = models.ForeignKey(
        "integration.FileObject", null=True, blank=True, on_delete=models.PROTECT
    )
    aidp_project_id = models.CharField(max_length=200, blank=True)
    aidp_subproject_id = models.CharField(max_length=200, blank=True)
    signing_confirmation_result = models.CharField(
        max_length=16,
        blank=True,
        choices=[("CONFIRMED", "已确认"), ("NOT_CONFIRMED", "未确认")],
    )
    signing_confirmed_at = models.DateTimeField(null=True, blank=True)
    signing_file = models.ForeignKey(
        "integration.FileObject",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="signing_quotes",
    )
    # Null means historical/unreviewed, not an assertion that signing was unnecessary.
    signing_required_at_review = models.BooleanField(null=True, blank=True)
    profit_url = models.URLField(max_length=2000, blank=True)
    version = models.PositiveIntegerField(default=1)
    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="submitted_quotes"
    )
    created_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="created_quotes"
    )
    updated_by = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="updated_quotes"
    )
    idempotency_key = models.CharField(max_length=128, null=True, blank=True)
    request_hash = models.CharField(max_length=64, blank=True)
    is_legacy = models.BooleanField(default=True)
    previous_quote = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT)
    submit_idempotency_key = models.CharField(max_length=128, null=True, blank=True)
    submit_request_hash = models.CharField(max_length=64, blank=True)

    class Meta:
        db_table = "project_quote"
        permissions = [
            ("perform_project_quotation", "执行项目报价"),
            ("request_quotation_amendment", "申请修改报价"),
            ("review_quotation_amendment", "审核报价修改"),
            ("apply_quotation_amendment", "直接修改报价"),
            ("adjust_quotation_history", "调整报价历史金额"),
            ("resolve_quotation_adjustment", "登记报价差额处理"),
            ("view_quotation", "查看报价"),
            ("change_quotation", "编辑提交报价"),
            ("review_quotation", "审核报价"),
            ("bypass_quotation_review", "报价免审提交"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(is_legacy=True)
                | models.Q(
                    project__isnull=False,
                    created_by__isnull=False,
                    round__gte=1,
                    round__isnull=False,
                ),
                name="quote_new_required_links",
            ),
            models.CheckConstraint(
                condition=models.Q(source="ORDINARY", source_application__isnull=True)
                & (models.Q(is_legacy=True) | models.Q(trial_result_revision__isnull=False))
                | models.Q(
                    source__in=["SUBPROJECT", "INITIATION"],
                    is_legacy=False,
                    source_application__isnull=False,
                    trial_result_revision__isnull=True,
                    status__in=["DRAFT", "SUCCEEDED", "TERMINATED"],
                )
                | models.Q(
                    source="HISTORICAL_IMPORT",
                    is_legacy=False,
                    source_application__isnull=True,
                    trial_result_revision__isnull=True,
                    status="SUCCEEDED",
                )
                | models.Q(
                    source="SUPPLEMENTARY",
                    is_legacy=False,
                    source_application__isnull=True,
                    manual_closure__isnull=False,
                    status__in=["DRAFT", "SUCCEEDED"],
                ),
                name="quote_source_required_links",
            ),
            models.CheckConstraint(
                condition=models.Q(manual_closure__isnull=True) | models.Q(source="SUPPLEMENTARY"),
                name="quote_closure_supplementary_only",
            ),
            models.UniqueConstraint(fields=["project", "round"], name="quote_project_round_uq"),
            models.UniqueConstraint(
                fields=["project"],
                condition=models.Q(status__in=["DRAFT", "SUBMITTED"], is_legacy=False),
                name="quote_project_active_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(is_legacy=True)
                | models.Q(status__in=["DRAFT", "TERMINATED"])
                | models.Q(unit_price__isnull=False, unit_price__gt=0),
                name="quote_submitted_price_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(is_legacy=True)
                | models.Q(
                    status__in=["DRAFT", "SUBMITTED", "RETURNED", "SUCCEEDED", "TERMINATED"]
                ),
                name="quote_new_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(is_legacy=True) | models.Q(currency="CNY"),
                name="quote_new_currency_cny",
            ),
            models.CheckConstraint(
                condition=models.Q(is_legacy=True)
                | models.Q(unit_price__isnull=True)
                | models.Q(unit_price__gte=0),
                name="quote_new_price_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(quoted_efficiency__isnull=True)
                | models.Q(quoted_efficiency__gt=0),
                name="quote_quoted_efficiency_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(is_legacy=True)
                | models.Q(status__in=["DRAFT", "TERMINATED"])
                | models.Q(
                    submitted_at__isnull=False,
                    submitted_by__isnull=False,
                    pricing_method__in=[value.value for value in PricingMethod],
                ),
                name="quote_submission_required_fields",
            ),
            models.UniqueConstraint(
                fields=["created_by", "idempotency_key"],
                condition=models.Q(is_legacy=False),
                name="quote_creator_idempotency_uq",
            ),
            models.UniqueConstraint(
                fields=["submitted_by", "submit_idempotency_key"],
                condition=models.Q(is_legacy=False),
                name="quote_submit_actor_key_uq",
            ),
        ]

    def __str__(self):
        return f"ProjectQuote:{self.pk}"


class ProjectQuoteEvent(models.Model):
    quote = models.ForeignKey(ProjectQuote, on_delete=models.PROTECT, related_name="events")
    action = models.CharField(max_length=32)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    recorded_at = models.DateTimeField(auto_now_add=True)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    reason = models.TextField(blank=True)
    objects = ImmutableAcceptanceEvents.as_manager()

    class Meta:
        db_table = "project_quote_event"
        ordering = ["id"]

    def __str__(self):
        return f"ProjectQuoteEvent:{self.pk}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Quote events are immutable")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Quote events are immutable")
