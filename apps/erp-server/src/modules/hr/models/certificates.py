"""MMOS 2.18.0 闭环 D 数据模型：
1. CertificateBaseplate（预盖章公司底板表）
2. CertificateTemplate & CertificateTemplateVersion（证明模板与不可变版本表）
3. CertificateApplication（证明申请/凭据登记表）
4. CertificateDispatchBatch / CertificateRecord / CertificateDeliveryAttempt（批量与飞书投递）
5. SchoolDocumentRecord（学校三类原件与用章记录表）
"""

from __future__ import annotations

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q

CODE_VALIDATOR = RegexValidator(
    regex=r"^[a-zA-Z0-9_-]{2,64}$",
    message="编码仅支持 2-64 位字母、数字、下划线或连字符",
)


class CertificateBaseplate(models.Model):
    class FileType(models.TextChoices):
        PDF = "pdf", "PDF 预盖章底板"
        PNG = "png", "PNG 预盖章底板"

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "草稿"
        APPROVED = "APPROVED", "已核准"
        DISABLED = "DISABLED", "已停用"

    id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey(
        "organization.Organization",
        on_delete=models.PROTECT,
        related_name="certificate_baseplates",
    )
    code = models.CharField(max_length=64, unique=True, validators=[CODE_VALIDATOR])
    name = models.CharField(max_length=128)
    file_path = models.CharField(max_length=512)
    file_name = models.CharField(max_length=255)
    file_sha256 = models.CharField(max_length=64)
    file_type = models.CharField(max_length=16, choices=FileType.choices, default=FileType.PDF)
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "hr_certificate_baseplate"
        default_permissions = ()
        indexes = [
            models.Index(fields=["company", "status"], name="hr_cert_bp_company_st_idx"),
        ]

    def __str__(self):
        return f"CertificateBaseplate:{self.code}"


class CertificateTemplate(models.Model):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "草稿"
        PUBLISHED = "PUBLISHED", "已发布"
        DISABLED = "DISABLED", "已停用"

    id = models.BigAutoField(primary_key=True)
    code = models.CharField(max_length=64, unique=True, validators=[CODE_VALIDATOR])
    name = models.CharField(max_length=128)
    company = models.ForeignKey(
        "organization.Organization",
        on_delete=models.PROTECT,
        related_name="certificate_templates",
    )
    certificate_type = models.CharField(max_length=64, db_index=True)
    baseplate = models.ForeignKey(
        "hr.CertificateBaseplate",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="templates",
    )
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )
    current_version = models.ForeignKey(
        "hr.CertificateTemplateVersion",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    allow_manual_select = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "hr_certificate_template"
        default_permissions = ()
        permissions = [
            ("view_certificate_templates", "查看证明模板与预盖章底板"),
            ("manage_certificate_templates", "管理证明模板与预盖章底板"),
            ("issue_certificates", "批量办理、预览与飞书推送证明"),
            ("manage_school_documents", "管理学校三类原件与用章记录"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "certificate_type"],
                condition=Q(status="PUBLISHED"),
                name="hr_cert_tpl_company_type_pub_uq",
            ),
        ]
        indexes = [
            models.Index(
                fields=["company", "certificate_type", "status"],
                name="hr_cert_tpl_co_type_st_idx",
            ),
        ]

    def __str__(self):
        return f"CertificateTemplate:{self.code}"


class CertificateTemplateVersion(models.Model):
    id = models.BigAutoField(primary_key=True)
    template = models.ForeignKey(
        "hr.CertificateTemplate",
        on_delete=models.PROTECT,
        related_name="versions",
    )
    version_no = models.PositiveIntegerField()
    baseplate = models.ForeignKey(
        "hr.CertificateBaseplate",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    source_file_path = models.CharField(max_length=512)
    file_name = models.CharField(max_length=255)
    file_sha256 = models.CharField(max_length=64)
    declared_variables = models.JSONField(default=list, blank=True)
    field_mappings = models.JSONField(default=list, blank=True)
    inspection_ok = models.BooleanField(default=False)
    inspection_errors = models.JSONField(default=list, blank=True)
    inspection_warnings = models.JSONField(default=list, blank=True)
    change_note = models.CharField(max_length=500, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "hr_certificate_template_version"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["template", "version_no"],
                name="hr_cert_tpl_ver_no_uq",
            ),
        ]
        indexes = [
            models.Index(fields=["template", "-version_no"], name="hr_cert_tpl_ver_ord_idx"),
        ]

    def __str__(self):
        return f"CertificateTemplateVersion:{self.template_id}:v{self.version_no}"


class CertificateApplication(models.Model):
    class SourceChannel(models.TextChoices):
        APPROVAL_SYNC = "APPROVAL_SYNC", "飞书审批同步"
        HR_MANUAL_EVIDENCE = "HR_MANUAL_EVIDENCE", "人事按实际审批凭据登记"
        RESIGNATION_AUTO = "RESIGNATION_AUTO", "离职双条件自动触发"

    class ApprovalStatus(models.TextChoices):
        PENDING = "PENDING", "审批中"
        APPROVED = "APPROVED", "审批通过"
        REJECTED = "REJECTED", "已驳回"

    id = models.BigAutoField(primary_key=True)
    person = models.ForeignKey(
        "hr.Person",
        on_delete=models.PROTECT,
        related_name="certificate_applications",
    )
    certificate_type = models.CharField(max_length=64, db_index=True)
    application_no = models.CharField(max_length=128, blank=True, default="", db_index=True)
    source_channel = models.CharField(
        max_length=32,
        choices=SourceChannel.choices,
        default=SourceChannel.APPROVAL_SYNC,
        db_index=True,
    )
    approval_status = models.CharField(
        max_length=24,
        choices=ApprovalStatus.choices,
        default=ApprovalStatus.PENDING,
        db_index=True,
    )
    evidence_note = models.CharField(max_length=500, blank=True, default="")
    evidence_file_path = models.CharField(max_length=512, blank=True, default="")
    applicable_period_start = models.DateField(null=True, blank=True)
    applicable_period_end = models.DateField(null=True, blank=True)
    source_resignation = models.ForeignKey(
        "hr.Resignation",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    source_personnel_change = models.ForeignKey(
        "hr.PersonnelChange",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    is_approval_readonly = models.BooleanField(default=False)
    application_fields = models.JSONField(default=dict, blank=True)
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
        db_table = "hr_certificate_application"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["application_no"],
                condition=~Q(application_no=""),
                name="hr_cert_app_no_nonempty_uq",
            ),
        ]
        indexes = [
            models.Index(
                fields=["person", "certificate_type", "approval_status"],
                name="hr_cert_app_p_type_st_idx",
            ),
        ]

    def __str__(self):
        return f"CertificateApplication:{self.pk}:{self.certificate_type}"


class CertificateDispatchBatch(models.Model):
    id = models.BigAutoField(primary_key=True)
    idempotency_key = models.CharField(max_length=128, unique=True)
    template = models.ForeignKey(
        "hr.CertificateTemplate",
        on_delete=models.PROTECT,
        related_name="dispatch_batches",
    )
    template_version = models.ForeignKey(
        "hr.CertificateTemplateVersion",
        on_delete=models.PROTECT,
        related_name="+",
    )
    sample_person_id = models.BigIntegerField(null=True, blank=True)
    preview_fingerprint = models.CharField(max_length=64, blank=True, default="")
    confirmed_scope_summary = models.JSONField(default=dict, blank=True)
    total_count = models.PositiveIntegerField(default=0)
    queued_count = models.PositiveIntegerField(default=0)
    sent_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    result_pending_count = models.PositiveIntegerField(default=0)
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
        db_table = "hr_certificate_dispatch_batch"
        default_permissions = ()
        indexes = [
            models.Index(fields=["-created_at"], name="hr_cert_batch_created_idx"),
        ]

    def __str__(self):
        return f"CertificateDispatchBatch:{self.pk}"


class CertificateRecord(models.Model):
    class Status(models.TextChoices):
        NEEDS_REVIEW = "NEEDS_REVIEW", "待核对"
        SKIPPED = "SKIPPED", "已跳过"
        QUEUED = "QUEUED", "排队推送中"
        SENDING = "SENDING", "推送中"
        SENT = "SENT", "已发送"
        FAILED = "FAILED", "发送失败"
        RESULT_PENDING = "RESULT_PENDING", "结果待查"

    id = models.BigAutoField(primary_key=True)
    batch = models.ForeignKey(
        "hr.CertificateDispatchBatch",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="records",
    )
    person = models.ForeignKey(
        "hr.Person",
        on_delete=models.PROTECT,
        related_name="certificate_records",
    )
    application = models.ForeignKey(
        "hr.CertificateApplication",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="records",
    )
    certificate_type = models.CharField(max_length=64, db_index=True)
    company = models.ForeignKey(
        "organization.Organization",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    source_contract_id = models.BigIntegerField(null=True, blank=True)
    template_version = models.ForeignKey(
        "hr.CertificateTemplateVersion",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="issued_records",
    )
    baseplate = models.ForeignKey(
        "hr.CertificateBaseplate",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    issue_date = models.DateField(null=True, blank=True)
    rendered_fields_snapshot = models.JSONField(default=dict, blank=True)
    manual_override_keys = models.JSONField(default=list, blank=True)
    pdf_file_path = models.CharField(max_length=512, blank=True, default="")
    pdf_sha256 = models.CharField(max_length=64, blank=True, default="")
    delivery_channel = models.CharField(max_length=32, default="FEISHU_BOT")
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.QUEUED,
        db_index=True,
    )
    skip_or_block_reason = models.TextField(blank=True, default="")
    resignation_dedup_key = models.CharField(
        max_length=128,
        null=True,
        blank=True,
        unique=True,
    )
    latest_message_id = models.CharField(max_length=128, blank=True, default="")
    latest_sent_at = models.DateTimeField(null=True, blank=True)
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
        db_table = "hr_certificate_record"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["application"],
                condition=models.Q(
                    application__isnull=False,
                    status__in=["QUEUED", "SENDING", "SENT", "RESULT_PENDING"],
                ),
                name="hr_cert_rec_active_app_uq",
            ),
        ]
        indexes = [
            models.Index(fields=["person", "-created_at"], name="hr_cert_rec_p_created_idx"),
            models.Index(fields=["status", "-created_at"], name="hr_cert_rec_st_created_idx"),
            models.Index(fields=["certificate_type", "status"], name="hr_cert_rec_type_st_idx"),
        ]

    def __str__(self):
        return f"CertificateRecord:{self.pk}:{self.certificate_type}:{self.status}"


class CertificateDeliveryAttempt(models.Model):
    class Status(models.TextChoices):
        SENDING = "SENDING", "发送中"
        SENT = "SENT", "已发送"
        FAILED = "FAILED", "明确失败"
        RESULT_PENDING = "RESULT_PENDING", "结果待查"

    id = models.BigAutoField(primary_key=True)
    record = models.ForeignKey(
        "hr.CertificateRecord",
        on_delete=models.CASCADE,
        related_name="attempts",
    )
    attempt_no = models.PositiveIntegerField(default=1)
    retry_of_attempt = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="retries",
    )
    recipient_person_id = models.BigIntegerField(db_index=True)
    verified_feishu_app_id = models.CharField(max_length=64, blank=True, default="")
    verified_receive_id_type = models.CharField(max_length=24, blank=True, default="user_id")
    verified_receive_id = models.CharField(max_length=128, blank=True, default="")
    verified_receive_id_masked = models.CharField(max_length=128, blank=True, default="")
    pdf_sha256 = models.CharField(max_length=64, blank=True, default="")
    delivery_key = models.CharField(max_length=160, unique=True)
    feishu_file_key = models.CharField(max_length=128, blank=True, default="")
    feishu_text_message_id = models.CharField(max_length=128, blank=True, default="")
    feishu_message_id = models.CharField(max_length=128, blank=True, default="")
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.SENDING,
        db_index=True,
    )
    error_code = models.CharField(max_length=64, blank=True, default="")
    error_message = models.TextField(blank=True, default="")
    sent_at = models.DateTimeField(null=True, blank=True)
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
        db_table = "hr_certificate_delivery_attempt"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["record", "attempt_no"],
                name="hr_cert_deliv_rec_no_uq",
            ),
        ]
        indexes = [
            models.Index(fields=["record", "-attempt_no"], name="hr_cert_deliv_rec_ord_idx"),
        ]

    def __str__(self):
        return f"CertificateDeliveryAttempt:{self.record_id}#{self.attempt_no}:{self.status}"


class SchoolDocumentRecord(models.Model):
    class DocType(models.TextChoices):
        INTERNSHIP_APPRAISAL = "INTERNSHIP_APPRAISAL", "实习鉴定表/考核表"
        INTERNSHIP_TRIPARTITE = "INTERNSHIP_TRIPARTITE", "实习三方协议"
        EMPLOYMENT_TRIPARTITE = "EMPLOYMENT_TRIPARTITE", "就业三方"

    class SealStatus(models.TextChoices):
        NOT_REQUESTED = "NOT_REQUESTED", "未申请用章"
        PENDING_APPROVAL = "PENDING_APPROVAL", "待审批/评估"
        APPROVED = "APPROVED", "已批准待用章"
        SEALED = "SEALED", "已用章归档"
        REJECTED = "REJECTED", "已驳回"

    id = models.BigAutoField(primary_key=True)
    person = models.ForeignKey(
        "hr.Person",
        on_delete=models.PROTECT,
        related_name="school_documents",
    )
    doc_type = models.CharField(max_length=32, choices=DocType.choices, db_index=True)
    internship_period_start = models.DateField(null=True, blank=True)
    internship_period_end = models.DateField(null=True, blank=True)
    source_contract_id = models.BigIntegerField(null=True, blank=True)
    company = models.ForeignKey(
        "organization.Organization",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    company_resolution_note = models.CharField(max_length=255, blank=True, default="")
    original_file_path = models.CharField(max_length=512)
    original_file_name = models.CharField(max_length=255)
    original_file_sha256 = models.CharField(max_length=64)
    seal_requested = models.BooleanField(default=False)
    seal_status = models.CharField(
        max_length=24,
        choices=SealStatus.choices,
        default=SealStatus.NOT_REQUESTED,
        db_index=True,
    )
    seal_approval_ref = models.CharField(max_length=128, blank=True, default="")
    final_file_path = models.CharField(max_length=512, blank=True, default="")
    final_file_name = models.CharField(max_length=255, blank=True, default="")
    final_file_sha256 = models.CharField(max_length=64, blank=True, default="")
    remark = models.CharField(max_length=500, blank=True, default="")
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "hr_school_document_record"
        default_permissions = ()
        indexes = [
            models.Index(fields=["person", "doc_type"], name="hr_school_doc_p_type_idx"),
            models.Index(fields=["seal_status", "-created_at"], name="hr_school_doc_st_idx"),
        ]

    def __str__(self):
        return f"SchoolDocumentRecord:{self.pk}:{self.doc_type}"
