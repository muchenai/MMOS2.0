"""财务四类飞书审批的归集记录。

审批事实、成本归集和实际付款分别保存：审批通过不等于已付款，本模型只承载"读到了什么"，
不产生任何日记账收支。付款回填依赖日记账章节，由后续能力读取本记录完成。
"""

from django.db import models


class PartTimeAttachmentArchive(models.Model):
    record = models.ForeignKey(
        "integration.FinanceApprovalRecord",
        on_delete=models.PROTECT,
        related_name="part_time_archives",
    )
    occurrence_key = models.CharField(max_length=256)
    source_reference = models.CharField(max_length=256)
    generation = models.PositiveIntegerField()
    state = models.CharField(max_length=24, default="PENDING")
    storage_name = models.CharField(max_length=512, blank=True)
    content_digest = models.CharField(max_length=64, blank=True)
    byte_count = models.PositiveIntegerField(null=True)
    lease = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    attempts = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=64, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["record", "occurrence_key"], name="integration_pt_attachment_uq"
            )
        ]

    def __str__(self):
        return f"Settlement attachment {self.pk}"


class FinanceApprovalRecord(models.Model):
    class ApprovalType(models.TextChoices):
        PROJECT_PAYMENT = "PROJECT_PAYMENT", "项目付款"
        EXPENSE_CLAIM = "EXPENSE_CLAIM", "费用报销"
        CORPORATE_PAYMENT = "CORPORATE_PAYMENT", "对公付款"
        LOAN_REQUEST = "LOAN_REQUEST", "借款"

    class ReadStatus(models.TextChoices):
        PENDING = "PENDING", "待读取"
        READ = "READ", "已读取"
        FAILED = "FAILED", "读取失败"

    class ProjectMatch(models.TextChoices):
        MATCHED = "MATCHED", "已唯一匹配"
        UNMATCHED = "UNMATCHED", "无法匹配"
        NOT_APPLICABLE = "NOT_APPLICABLE", "不适用"

    id = models.BigAutoField(primary_key=True)
    approval_type = models.CharField(max_length=32, choices=ApprovalType.choices)
    # Source identity, never the display name: the same approval must stay one record.
    source_approval_code = models.CharField(max_length=128)
    source_instance_code = models.CharField(max_length=128, blank=True, default="")

    config = models.ForeignKey(
        "integration.FeishuSyncConfig", null=True, blank=True, on_delete=models.PROTECT
    )
    app_id = models.CharField(max_length=64, null=True, blank=True)
    tenant_key = models.CharField(max_length=128, null=True, blank=True)
    source_applicant_open_id = models.CharField(max_length=128, blank=True, default="")
    version = models.PositiveIntegerField(default=1)
    read_generation = models.PositiveBigIntegerField(default=0)
    approved_generation = models.PositiveBigIntegerField(default=0)
    approved_snapshot = models.JSONField(default=dict, blank=True)
    source_completeness = models.JSONField(default=dict, blank=True)
    approved_config_hash = models.CharField(max_length=64, blank=True, default="")
    approved_config_version = models.PositiveIntegerField(null=True, blank=True)
    last_attempt_at = models.DateTimeField(null=True, blank=True)

    conclusion = models.CharField(max_length=32, blank=True, default="")
    approved_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, default="CNY")

    # Raw application facts stay as read; nothing here is invented.
    application = models.JSONField(default=dict, blank=True)
    attachments = models.JSONField(default=list, blank=True)

    project_code = models.CharField(max_length=64, blank=True, default="")
    project_name = models.CharField(max_length=200, blank=True, default="")
    project_match = models.CharField(
        max_length=16, choices=ProjectMatch.choices, default=ProjectMatch.NOT_APPLICABLE
    )
    project = models.ForeignKey(
        "annotation.Project", null=True, blank=True, on_delete=models.PROTECT
    )
    match_reason = models.CharField(max_length=500, blank=True, default="")

    # Expense claims only: the real invoice number, recognised or entered by finance.
    invoice_number = models.CharField(max_length=128, blank=True, default="")
    invoice_confirmed = models.BooleanField(default=False)

    read_status = models.CharField(
        max_length=16, choices=ReadStatus.choices, default=ReadStatus.PENDING
    )
    read_at = models.DateTimeField(null=True, blank=True)
    failure_reason = models.CharField(max_length=500, blank=True, default="")
    last_success_at = models.DateTimeField(null=True, blank=True)
    source_digest = models.CharField(max_length=64, blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "finance_approval_record"
        permissions = [
            ("view_finance_approval", "查看财务审批记录"),
            ("read_finance_approval", "读取财务审批"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["app_id", "tenant_key", "source_instance_code"],
                condition=models.Q(app_id__isnull=False, tenant_key__isnull=False)
                & ~models.Q(app_id="")
                & ~models.Q(tenant_key="")
                & ~models.Q(source_instance_code=""),
                name="finance_approval_instance_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(approved_amount__isnull=True) | models.Q(approved_amount__gte=0),
                name="finance_approval_amount_nonneg",
            ),
            models.CheckConstraint(
                condition=models.Q(currency__in=["CNY", "USD", "SGD", "HKD", "MYR"]),
                name="finance_approval_currency_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(project_match__in=["MATCHED", "UNMATCHED", "NOT_APPLICABLE"]),
                name="finance_approval_project_match_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(project_match="MATCHED", project__isnull=False)
                | ~models.Q(project_match="MATCHED"),
                name="finance_approval_matched_requires_project",
            ),
            # A failed read must not erase what the last success stored.
            models.CheckConstraint(
                condition=~models.Q(read_status="READ") | models.Q(read_at__isnull=False),
                name="finance_approval_read_requires_time",
            ),
        ]

    def __str__(self):
        return f"FinanceApprovalRecord:{self.pk}"


class FinanceApprovalReadJob(models.Model):
    record = models.ForeignKey(
        FinanceApprovalRecord, on_delete=models.PROTECT, related_name="read_jobs"
    )
    generation = models.PositiveBigIntegerField()
    request_key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    trigger = models.CharField(max_length=16, choices=[("EVENT", "事件"), ("MANUAL", "人工重试")])
    event_key = models.CharField(max_length=64, null=True, blank=True, unique=True)
    external_event_id = models.CharField(max_length=128, blank=True, default="")
    event_version = models.PositiveBigIntegerField(null=True, blank=True)
    event_status = models.CharField(max_length=32, blank=True, default="")
    payload_hash = models.CharField(max_length=64, blank=True, default="")
    requested_by = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.PROTECT)
    config_version = models.PositiveIntegerField()
    state = models.CharField(
        max_length=16,
        default="PENDING",
        choices=[
            ("PENDING", "待读取"),
            ("PROCESSING", "读取中"),
            ("SUCCEEDED", "读取成功"),
            ("FAILED", "读取失败"),
            ("STALE", "已忽略旧任务"),
        ],
    )
    attempt_count = models.PositiveSmallIntegerField(default=0)
    enqueue_attempts = models.PositiveSmallIntegerField(default=0)
    worker_token = models.UUIDField(null=True, blank=True)
    lease_until = models.DateTimeField(null=True, blank=True)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=64, blank=True, default="")
    result_snapshot = models.JSONField(default=dict, blank=True)
    before_digest = models.CharField(max_length=64, blank=True, default="")
    after_digest = models.CharField(max_length=64, blank=True, default="")
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["record", "generation"], name="finance_read_generation_uq"
            ),
            models.UniqueConstraint(
                fields=["record", "request_key"], name="finance_read_request_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(attempt_count__lte=4), name="finance_read_attempts_bounded"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    state__in=["PENDING", "PROCESSING", "SUCCEEDED", "FAILED", "STALE"]
                ),
                name="finance_read_state_valid",
            ),
        ]
        indexes = [models.Index(fields=["state", "next_attempt_at"], name="finance_read_due_idx")]

    def __str__(self):
        return f"FinanceApprovalReadJob:{self.pk}"


class FinanceApprovalHistoryRun(models.Model):
    config = models.ForeignKey("integration.FeishuSyncConfig", on_delete=models.PROTECT)
    requested_by = models.ForeignKey("iam.User", null=True, on_delete=models.PROTECT)
    request_key = models.CharField(max_length=128)
    config_version = models.PositiveIntegerField()
    config_hash = models.CharField(max_length=64)
    scope = models.JSONField()
    page_token = models.TextField(blank=True, default="")
    state = models.CharField(
        max_length=16,
        default="PENDING",
        choices=[
            (value, value)
            for value in (
                "PENDING",
                "PROCESSING",
                "READING",
                "PARTIAL",
                "SUCCEEDED",
                "FAILED",
                "STALE",
            )
        ],
    )
    scan_complete = models.BooleanField(default=False)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    worker_token = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    next_attempt_at = models.DateTimeField(null=True)
    error_code = models.CharField(max_length=64, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["config", "request_key"], name="finance_history_request_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(attempt_count__lte=4), name="finance_history_attempts_bounded"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    state__in=[
                        "PENDING",
                        "PROCESSING",
                        "READING",
                        "PARTIAL",
                        "SUCCEEDED",
                        "FAILED",
                        "STALE",
                    ]
                ),
                name="finance_history_state_valid",
            ),
        ]

    def __str__(self):
        return f"FinanceApprovalHistoryRun:{self.pk}"


class FinanceApprovalHistoryItem(models.Model):
    run = models.ForeignKey(
        FinanceApprovalHistoryRun, on_delete=models.PROTECT, related_name="items"
    )
    record = models.ForeignKey(FinanceApprovalRecord, on_delete=models.PROTECT)
    job = models.ForeignKey(FinanceApprovalReadJob, on_delete=models.PROTECT)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["run", "record"], name="finance_history_record_uq")
        ]

    def __str__(self):
        return f"FinanceApprovalHistoryItem:{self.pk}"
