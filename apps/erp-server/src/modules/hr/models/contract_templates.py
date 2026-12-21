"""MMOS 2.18.0 合同模板不可变版本库、多维发送规则与签约主体电子签配置模型。"""

from __future__ import annotations

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q

TEMPLATE_CODE_VALIDATOR = RegexValidator(
    regex=r"^[a-zA-Z0-9_-]{2,64}$",
    message="模板编码仅支持 2-64 位字母、数字、下划线或连字符",
)


class ContractTemplate(models.Model):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "草稿"
        PUBLISHED = "PUBLISHED", "已发布"
        DISABLED = "DISABLED", "已停用"

    class SigningOrder(models.TextChoices):
        EMPLOYEE_FIRST = "EMPLOYEE_FIRST", "员工先签，企业静默盖章"
        COMPANY_FIRST = "COMPANY_FIRST", "企业先签（预留）"

    id = models.BigAutoField(primary_key=True)
    code = models.CharField(
        max_length=64,
        unique=True,
        validators=[TEMPLATE_CODE_VALIDATOR],
    )
    name = models.CharField(max_length=128)
    contract_type = models.CharField(max_length=64, db_index=True)
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )
    current_version = models.ForeignKey(
        "hr.ContractTemplateVersion",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    signing_order = models.CharField(
        max_length=24,
        choices=SigningOrder.choices,
        default=SigningOrder.EMPLOYEE_FIRST,
    )
    enable_cross_page_seal = models.BooleanField(default=False)
    cross_page_seal_config = models.JSONField(default=dict, blank=True)
    sign_anchors = models.JSONField(default=dict, blank=True)
    default_term_config = models.JSONField(default=dict, blank=True)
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
        db_table = "hr_contract_template"
        default_permissions = ()
        permissions = [
            ("view_contract_templates", "查看合同模板、规则与签约主体配置"),
            ("manage_contract_templates", "管理合同模板、规则与签约主体配置"),
            ("dispatch_contracts", "批量发合同、外部认领与催签链接"),
        ]
        indexes = [
            models.Index(fields=["status", "contract_type"], name="hr_contract_tpl_status_idx"),
        ]

    def __str__(self):
        return f"ContractTemplate:{self.code}"


class ContractTemplateVersion(models.Model):
    id = models.BigAutoField(primary_key=True)
    template = models.ForeignKey(
        ContractTemplate,
        on_delete=models.PROTECT,
        related_name="versions",
    )
    version_no = models.PositiveIntegerField()
    source_file_path = models.CharField(max_length=512)
    file_name = models.CharField(max_length=255)
    file_sha256 = models.CharField(max_length=64)
    declared_variables = models.JSONField(default=list, blank=True)
    field_mappings = models.JSONField(default=list, blank=True)
    detected_anchors = models.JSONField(default=dict, blank=True)
    sign_anchors_snapshot = models.JSONField(default=dict, blank=True)
    enable_cross_page_seal_snapshot = models.BooleanField(default=False)
    cross_page_seal_config_snapshot = models.JSONField(default=dict, blank=True)
    default_term_config_snapshot = models.JSONField(default=dict, blank=True)
    inspection_ok = models.BooleanField(default=False)
    inspection_errors = models.JSONField(default=list, blank=True)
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
        db_table = "hr_contract_template_version"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["template", "version_no"],
                name="hr_contract_tpl_ver_unique",
            ),
        ]
        ordering = ["-version_no"]

    def __str__(self):
        return f"ContractTemplateVersion:{self.template_id}:v{self.version_no}"


class ContractDispatchRule(models.Model):
    class Scene(models.TextChoices):
        ONBOARDING = "ONBOARDING", "入职"
        RENEWAL = "RENEWAL", "续签"
        CONVERSION = "CONVERSION", "实习留任"

    class TriggerMode(models.TextChoices):
        MANUAL_CONFIRM = "MANUAL_CONFIRM", "人工预览确认发送"
        AUTO_DISPATCH = "AUTO_DISPATCH", "自动发送（仅实习生入职/续签）"

    class PayUnit(models.TextChoices):
        ANY = "", "不限"
        MONTHLY = "MONTHLY", "月薪"
        DAILY = "DAILY", "日薪"
        HOURLY = "HOURLY", "时薪"

    id = models.BigAutoField(primary_key=True)
    name = models.CharField(max_length=128)
    scene = models.CharField(max_length=24, choices=Scene.choices, db_index=True)
    trigger_mode = models.CharField(
        max_length=24,
        choices=TriggerMode.choices,
        default=TriggerMode.MANUAL_CONFIRM,
    )
    priority = models.PositiveIntegerField(default=100, db_index=True)
    is_enabled = models.BooleanField(default=False, db_index=True)
    template = models.ForeignKey(
        ContractTemplate,
        on_delete=models.PROTECT,
        related_name="dispatch_rules",
    )
    template_ids_reserved = models.JSONField(default=list, blank=True)
    company_ids = models.JSONField(default=list, blank=True)
    employment_types = models.JSONField(default=list, blank=True)
    department_ids = models.JSONField(default=list, blank=True)
    position_ids = models.JSONField(default=list, blank=True)
    position_keywords = models.JSONField(default=list, blank=True)
    pay_unit = models.CharField(
        max_length=24,
        choices=PayUnit.choices,
        blank=True,
        default="",
    )
    salary_min = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    salary_max = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    condition_fingerprint = models.CharField(max_length=64, db_index=True)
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
        db_table = "hr_contract_dispatch_rule"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["scene", "condition_fingerprint", "priority"],
                condition=Q(is_enabled=True),
                name="hr_contract_rule_active_conflict_uniq",
            ),
        ]
        indexes = [
            models.Index(
                fields=["scene", "is_enabled", "priority"],
                name="hr_contract_rule_scene_idx",
            ),
        ]
        ordering = ["priority", "id"]

    def __str__(self):
        return f"ContractDispatchRule:{self.pk}:{self.name}"


class ContractSigningEntityConfig(models.Model):
    id = models.BigAutoField(primary_key=True)
    company = models.OneToOneField(
        "organization.Organization",
        on_delete=models.PROTECT,
        related_name="contract_signing_config",
    )
    fadada_corp_open_id = models.CharField(max_length=128)
    default_seal_id = models.CharField(max_length=128)
    cross_page_seal_id = models.CharField(max_length=128, blank=True, default="")
    silent_sign_enabled = models.BooleanField(default=False)
    legal_representative = models.CharField(max_length=64, blank=True, default="")
    registered_address = models.CharField(max_length=255, blank=True, default="")
    contact_phone = models.CharField(max_length=64, blank=True, default="")
    last_verified_at = models.DateTimeField(null=True, blank=True)
    last_verify_result = models.JSONField(default=dict, blank=True)
    is_enabled = models.BooleanField(default=False, db_index=True)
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
        db_table = "hr_contract_signing_entity_config"
        default_permissions = ()
        ordering = ["company_id"]

    def __str__(self):
        return f"ContractSigningEntityConfig:{self.company_id}"
