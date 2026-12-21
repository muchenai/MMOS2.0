"""2.17 工资条：锁账资格与不可改写的出具版本分开，未变人员沿用已出具版本。"""

from django.db import models


class PayslipVersion(models.Model):
    close = models.ForeignKey(
        "payroll.PayrollCloseVersion", on_delete=models.PROTECT, related_name="+"
    )
    person_id = models.PositiveBigIntegerField()
    month = models.CharField(max_length=7)
    version = models.PositiveIntegerField()
    employee_groups = models.JSONField()  # 只存已过滤的员工版；无 AS、备注、完整卡证号或电话。
    as_difference = models.CharField(max_length=64, blank=True)
    correction_reason = models.TextField(blank=True)  # 内部核准原因，不夹带进员工文件。
    employee_reason = models.CharField(max_length=500, blank=True)
    generated_by = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    generated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        permissions = [
            ("view_payslips", "查看个人脱敏工资条"),
            ("manage_payslips", "核对工资条及登记送达和异议"),
            ("export_payslips", "受控导出员工工资条文件"),
            ("export_salary_settlement", "受控导出锁账发薪与报税底表"),
            ("view_payslip_summary", "查看工资条全月汇总（不含个人）"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["close", "person_id"], name="pay_slip_version_uniq"),
            models.UniqueConstraint(
                fields=["month", "person_id", "version"], name="pay_slip_person_ver_uniq"
            ),
        ]

    def __str__(self):
        return f"PayslipVersion:{self.pk}"


class PayslipEligibility(models.Model):
    class State(models.TextChoices):
        PENDING = "PENDING", "待生成"
        GENERATED = "GENERATED", "待导出"
        EXPORTED = "EXPORTED", "已导出"
        DELIVERED = "DELIVERED", "已送达"
        DISPUTED = "DISPUTED", "存在线下异议"

    close = models.ForeignKey(
        "payroll.PayrollCloseVersion", on_delete=models.PROTECT, related_name="+"
    )
    month = models.CharField(max_length=7, db_index=True)
    close_version = models.PositiveIntegerField()
    person_id = models.PositiveBigIntegerField()
    employee_no = models.CharField(max_length=100)
    name = models.CharField(max_length=200)
    department = models.CharField(max_length=300, blank=True)
    employment_status = models.CharField(max_length=64, blank=True)
    fingerprint = models.CharField(max_length=64)
    generation_error = models.CharField(max_length=120, blank=True)
    redelivery = models.BooleanField(default=False)
    as_difference = models.CharField(max_length=64, null=True)
    changed_groups = models.JSONField(default=list)
    slip = models.ForeignKey(PayslipVersion, on_delete=models.PROTECT, null=True, related_name="+")
    state = models.CharField(max_length=16, choices=State, default=State.PENDING)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["close", "person_id"], name="pay_slip_eligible_uniq")
        ]

    def __str__(self):
        return f"PayslipEligibility:{self.pk}"


class PayslipCommandReceipt(models.Model):
    close = models.ForeignKey(
        "payroll.PayrollCloseVersion", on_delete=models.PROTECT, related_name="+"
    )
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    key = models.UUIDField()
    action = models.CharField(max_length=32)
    digest = models.CharField(max_length=64)
    result = models.JSONField(default=dict)  # 只允许领域 ID 与数量，禁止明细或异议备注。
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["close", "actor", "key"], name="pay_slip_command_uniq")
        ]

    def __str__(self):
        return f"PayslipCommandReceipt:{self.pk}"


class PayslipExport(models.Model):
    class State(models.TextChoices):
        QUEUED = "QUEUED", "待生成"
        RUNNING = "RUNNING", "生成中"
        READY = "READY", "可下载"
        FAILED = "FAILED", "生成失败"

    close = models.ForeignKey(
        "payroll.PayrollCloseVersion", on_delete=models.PROTECT, related_name="+"
    )
    requested_by = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    month = models.CharField(max_length=7)
    kind = models.CharField(max_length=16)
    file_format = models.CharField(max_length=8)
    selection = models.JSONField()  # [person_id, slip_id]；正式底表的第二列为空。
    entity_id = models.PositiveBigIntegerField(null=True)
    historical = models.BooleanField(default=False)
    total = models.CharField(max_length=64, blank=True)
    config_digest = models.CharField(max_length=64, blank=True)
    state = models.CharField(max_length=16, choices=State, default=State.QUEUED)
    error_code = models.CharField(max_length=48, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    lease = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    storage_key = models.CharField(max_length=300, blank=True)  # 私有密文，不使用 FileField.url。
    key_version = models.CharField(max_length=64, blank=True)
    filename = models.CharField(max_length=160, blank=True)
    sha256 = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()

    def __str__(self):
        return f"PayslipExport:{self.pk}"


class PayslipDeliveryLog(models.Model):
    eligibility = models.ForeignKey(PayslipEligibility, on_delete=models.PROTECT, related_name="+")
    slip = models.ForeignKey(PayslipVersion, on_delete=models.PROTECT, related_name="+")
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    export = models.ForeignKey(PayslipExport, on_delete=models.PROTECT, null=True, related_name="+")
    action = models.CharField(max_length=16)
    note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()

    def __str__(self):
        return f"PayslipDeliveryLog:{self.pk}"


class PayslipDispute(models.Model):
    eligibility = models.ForeignKey(PayslipEligibility, on_delete=models.PROTECT, related_name="+")
    slip = models.ForeignKey(PayslipVersion, on_delete=models.PROTECT, related_name="+")
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    action = models.CharField(max_length=16)  # OPEN / RESOLVE，追加而非覆盖旧记录。
    note = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()

    def __str__(self):
        return f"PayslipDispute:{self.pk}"
