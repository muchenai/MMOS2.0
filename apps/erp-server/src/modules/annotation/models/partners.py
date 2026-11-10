"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

from django.db import models

from ..customer_names import company_taxpayer_key, customer_name_key


class Customer(models.Model):
    customer_id = models.BigAutoField(primary_key=True)
    customer_code = models.CharField(max_length=64, unique=True)
    customer_name = models.CharField(max_length=200)
    customer_full_name = models.CharField(max_length=200, blank=True, default="")
    taxpayer_id = models.CharField(max_length=64, blank=True, default="")
    # Billing details stay optional at the database level: a missing value shows as
    # "待补充" on the invoice work item instead of blocking the customer save.
    contact_name = models.CharField(max_length=100, blank=True, default="")
    invoice_project_name = models.CharField(max_length=200, blank=True, default="")
    tax_classification_code = models.CharField(max_length=64, blank=True, default="")
    payment_terms_days = models.PositiveIntegerField(null=True, blank=True)
    requires_quotation_signing = models.BooleanField(default=False)
    project_prefix = models.CharField(max_length=16, unique=True, null=True, blank=True)
    status = models.CharField(max_length=16, default="ACTIVE")
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "customer"
        constraints = [
            models.UniqueConstraint(
                customer_name_key("customer_name"), name="customer_name_normalized_uq"
            )
        ]
        permissions = [
            ("manage_customers", "维护项目客户与编号前缀"),
            ("view_customers", "查看完整客户资料"),
            ("create_customer", "新增客户"),
            ("edit_customer", "编辑客户资料"),
            ("set_customer_status", "启停客户"),
        ]

    def __str__(self):
        return f"Customer:{self.pk}"


class CustomerNumberSequence(models.Model):
    key = models.CharField(max_length=16, primary_key=True)
    customer_code_value = models.PositiveBigIntegerField(default=0)
    project_prefix_value = models.PositiveBigIntegerField(default=0)

    class Meta:
        db_table = "annotation_customer_identifier_sequence"

    def __str__(self):
        return f"CustomerNumberSequence:{self.pk}"


class CustomerCompany(models.Model):
    company_id = models.BigAutoField(primary_key=True)
    company_code = models.CharField(max_length=64, unique=True)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="companies")
    short_name = models.CharField(max_length=200)
    full_name = models.CharField(max_length=200)
    taxpayer_id = models.CharField(max_length=64)
    invoice_project_name = models.CharField(max_length=200, blank=True, default="")
    tax_classification_code = models.CharField(max_length=64, blank=True, default="")
    payment_terms_days = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=16, default="ACTIVE")
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "annotation_customer_company"
        constraints = [
            models.UniqueConstraint(
                company_taxpayer_key("taxpayer_id"), name="company_taxpayer_normalized_uq"
            ),
            models.CheckConstraint(
                condition=~models.Q(taxpayer_id__regex=r"^\s*$"), name="company_taxpayer_nonempty"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["ACTIVE", "INACTIVE"]), name="company_status_valid"
            ),
        ]
        permissions = [("change_project_company", "补填及更正项目公司主体")]

    def __str__(self):
        return f"CustomerCompany:{self.pk}"


class CustomerCompanyNumberSequence(models.Model):
    key = models.CharField(max_length=16, primary_key=True)
    value = models.PositiveBigIntegerField(default=0)

    def __str__(self):
        return f"CustomerCompanyNumberSequence:{self.pk}"


class CustomerCompanyMutation(models.Model):
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    key = models.CharField(max_length=128)
    payload_hash = models.CharField(max_length=64)
    company_id = models.PositiveBigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["actor", "key"], name="company_mutation_actor_key_uq")
        ]

    def __str__(self):
        return f"CustomerCompanyMutation:{self.pk}"


class CustomerCompanyCodeReservation(models.Model):
    code = models.CharField(max_length=64, primary_key=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"CustomerCompanyCodeReservation:{self.pk}"


class Supplier(models.Model):
    supplier_id = models.BigAutoField(primary_key=True)
    supplier_code = models.CharField(max_length=64, unique=True)
    supplier_name = models.CharField(max_length=200)
    status = models.CharField(max_length=16, default="ACTIVE")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "supplier"

    def __str__(self):
        return f"Supplier:{self.pk}"
