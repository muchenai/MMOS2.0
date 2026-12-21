"""MMOS 2.18.0 闭环 B：Offer 薪酬清洗快照与批量发合同批次/明细模型。"""

from __future__ import annotations

from django.conf import settings
from django.db import models


class OfferCompensationSnapshot(models.Model):
    """飞书 Offer 审批底表（tblY0I2ZMgD6XbQ8）审批通过记录的清洗快照。"""

    id = models.BigAutoField(primary_key=True)
    recruitment_number = models.CharField(max_length=64, unique=True)
    feishu_record_id = models.CharField(max_length=128, blank=True, default="")
    approval_status = models.CharField(max_length=32, default="通过")
    source_created_at = models.DateTimeField(null=True, blank=True)
    department_label = models.CharField(max_length=128, blank=True, default="")
    employment_nature = models.CharField(max_length=64, blank=True, default="")
    position_category = models.CharField(max_length=128, blank=True, default="")
    position_title = models.CharField(max_length=128, blank=True, default="")
    grade_level = models.CharField(max_length=64, blank=True, default="")

    regular_p = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    regular_a = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    regular_m = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    regular_base_salary = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    # 绩效/奖金（V）原文留存供参考，严禁计入基本工资合计
    performance_v_raw = models.CharField(max_length=255, blank=True, default="")

    probation_p = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    probation_a = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    probation_m = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    probation_base_salary = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )

    inferred_pay_unit = models.CharField(max_length=24, blank=True, default="")
    probation_salary_raw = models.CharField(max_length=255, blank=True, default="")
    regular_salary_raw = models.CharField(max_length=255, blank=True, default="")
    salary_parse_error = models.CharField(max_length=255, blank=True, default="")
    raw_payload = models.JSONField(default=dict, blank=True)
    synced_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "hr_offer_compensation_snapshot"
        default_permissions = ()
        indexes = [
            models.Index(fields=["updated_at"], name="hr_offer_comp_updated_idx"),
        ]

    def __str__(self):
        return f"OfferCompensationSnapshot:{self.recruitment_number}"


class ContractDispatchBatch(models.Model):
    class EntrySource(models.TextChoices):
        ONBOARDING_LIST = "ONBOARDING_LIST", "入职清单"
        RENEWAL_LIST = "RENEWAL_LIST", "续签列表"
        CONTRACT_MANAGEMENT = "CONTRACT_MANAGEMENT", "人员合同管理"

    class SelectionMode(models.TextChoices):
        UNIFIED_TEMPLATE = "UNIFIED_TEMPLATE", "统一模板"
        RULE_MATCHED = "RULE_MATCHED", "按规则预匹配"

    id = models.BigAutoField(primary_key=True)
    idempotency_key = models.CharField(max_length=128, unique=True)
    entry_source = models.CharField(
        max_length=32,
        choices=EntrySource.choices,
        db_index=True,
    )
    selection_mode = models.CharField(
        max_length=24,
        choices=SelectionMode.choices,
        default=SelectionMode.RULE_MATCHED,
    )
    default_template = models.ForeignKey(
        "hr.ContractTemplate",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="dispatch_batches",
    )
    sample_person_id = models.BigIntegerField(null=True, blank=True)
    preview_fingerprint = models.CharField(max_length=64, blank=True, default="")
    confirmed_scope_summary = models.JSONField(default=dict, blank=True)

    total_count = models.PositiveIntegerField(default=0)
    queued_count = models.PositiveIntegerField(default=0)
    dispatched_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    needs_review_count = models.PositiveIntegerField(default=0)
    skipped_count = models.PositiveIntegerField(default=0)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "hr_contract_dispatch_batch"
        default_permissions = ()
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"ContractDispatchBatch:{self.pk}:{self.entry_source}"


class ContractDispatchBatchItem(models.Model):
    class ItemStatus(models.TextChoices):
        QUEUED = "QUEUED", "排队中"
        RENDERING = "RENDERING", "渲染准备中"
        SENT_TO_FADADA = "SENT_TO_FADADA", "已发送签署"
        SIGNED = "SIGNED", "已签署归档"
        FAILED = "FAILED", "发送失败"
        NEEDS_REVIEW = "NEEDS_REVIEW", "待核对"
        SKIPPED = "SKIPPED", "已跳过"

    id = models.BigAutoField(primary_key=True)
    batch = models.ForeignKey(
        ContractDispatchBatch,
        on_delete=models.CASCADE,
        related_name="items",
    )
    person = models.ForeignKey(
        "hr.Person",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="contract_dispatch_items",
    )
    onboarding_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    renewal_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    part_time_exception_request = models.ForeignKey(
        "hr.PartTimeContractExceptionRequest",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="dispatch_items",
    )
    external_subject_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    scene = models.CharField(max_length=24, default="ONBOARDING")
    company = models.ForeignKey(
        "organization.Organization",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    signing_entity_config_id = models.BigIntegerField(null=True, blank=True)
    template_version = models.ForeignKey(
        "hr.ContractTemplateVersion",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="dispatch_items",
    )
    matched_rule = models.ForeignKey(
        "hr.ContractDispatchRule",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="dispatch_items",
    )
    contract = models.OneToOneField(
        "hr.EmploymentContract",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="dispatch_item",
    )
    system_fields = models.JSONField(default=dict, blank=True)
    field_overrides = models.JSONField(default=dict, blank=True)
    resolved_fields = models.JSONField(default=dict, blank=True)
    template_switch_reason = models.CharField(max_length=255, blank=True, default="")
    item_status = models.CharField(
        max_length=24,
        choices=ItemStatus.choices,
        default=ItemStatus.QUEUED,
        db_index=True,
    )
    error_code = models.CharField(max_length=64, blank=True, default="")
    error_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "hr_contract_dispatch_batch_item"
        default_permissions = ()
        indexes = [
            models.Index(fields=["batch", "item_status"], name="hr_ctr_batch_item_st_idx"),
            models.Index(fields=["item_status", "updated_at"], name="hr_ctr_item_st_upd_idx"),
        ]
        ordering = ["id"]

    def __str__(self):
        return f"ContractDispatchBatchItem:{self.batch_id}:{self.pk}:{self.item_status}"
