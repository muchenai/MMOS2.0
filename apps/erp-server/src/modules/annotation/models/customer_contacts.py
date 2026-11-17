"""Signed-customer contacts, current project selections and frozen business history."""

from django.db import models
from django.db.models.functions import Trim


class CustomerContact(models.Model):
    customer = models.ForeignKey("Customer", on_delete=models.PROTECT, related_name="contacts")
    company = models.ForeignKey(
        "CustomerCompany", null=True, blank=True, on_delete=models.PROTECT, related_name="contacts"
    )
    name = models.TextField()
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                models.F("company"), Trim("name"), name="company_contact_name_uq"
            ),
            models.CheckConstraint(condition=~models.Q(name=""), name="contact_name_not_empty"),
        ]
        permissions = [
            ("view_customer_contacts", "查看全部客户联系人"),
            ("manage_customer_contacts", "维护客户联系人"),
            ("view_customer_visits", "查看客户拜访"),
            ("manage_customer_visits", "维护客户拜访"),
            ("manage_project_customers", "维护全部项目客户信息"),
        ]

    def __str__(self):
        return f"CustomerContact:{self.pk}"


class CustomerContactVisit(models.Model):
    contact = models.ForeignKey(CustomerContact, on_delete=models.PROTECT, related_name="visits")
    company = models.ForeignKey(
        "CustomerCompany", null=True, blank=True, on_delete=models.PROTECT, related_name="visits"
    )
    company_snapshot = models.JSONField(default=dict)
    customer_snapshot = models.JSONField(default=dict)
    visit_date = models.DateField()
    content = models.TextField()
    next_visit_ddl = models.TextField(blank=True)
    open_issues = models.TextField(blank=True)
    remarks = models.TextField(blank=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"CustomerContactVisit:{self.pk}"


class CustomerContactVisitHistory(models.Model):
    visit = models.ForeignKey(
        CustomerContactVisit, on_delete=models.PROTECT, related_name="history"
    )
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    actor_name = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"CustomerContactVisitHistory:{self.pk}"


class ProjectCustomerProfile(models.Model):
    project = models.OneToOneField(
        "Project", on_delete=models.PROTECT, related_name="customer_profile"
    )
    customer_type = models.CharField(max_length=6, null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(customer_type__in=["DIRECT", "RESELL"])
                | models.Q(customer_type__isnull=True),
                name="project_customer_type_valid",
            )
        ]

    def __str__(self):
        return f"ProjectCustomerProfile:{self.pk}"


class ProjectCustomerContact(models.Model):
    project = models.ForeignKey(
        "Project", on_delete=models.PROTECT, related_name="customer_contacts"
    )
    contact = models.ForeignKey(
        CustomerContact, on_delete=models.PROTECT, related_name="project_roles"
    )
    role = models.CharField(max_length=12)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["project", "role", "contact"], name="project_customer_role_contact_uq"
            ),
            models.CheckConstraint(
                condition=models.Q(role__in=["customer_poc", "customer_pm", "resource_bp"]),
                name="project_customer_role_valid",
            ),
        ]

    def __str__(self):
        return f"ProjectCustomerContact:{self.pk}"


class ProjectCustomerHistory(models.Model):
    project = models.ForeignKey(
        "Project", on_delete=models.PROTECT, related_name="customer_history"
    )
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    contacts = models.ManyToManyField(CustomerContact, related_name="project_history")
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    actor_name = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"ProjectCustomerHistory:{self.pk}"


class ApplicationCustomerContactReference(models.Model):
    application = models.ForeignKey(
        "ProjectInitiationRequest",
        on_delete=models.PROTECT,
        related_name="customer_contact_references",
    )
    contact = models.ForeignKey(
        CustomerContact, on_delete=models.PROTECT, related_name="application_references"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["application", "contact"], name="application_customer_contact_uq"
            )
        ]

    def __str__(self):
        return f"ApplicationCustomerContactReference:{self.pk}"


class CustomerContactCommand(models.Model):
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT, related_name="+")
    operation = models.CharField(max_length=32)
    idempotency_key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    result_id = models.PositiveBigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "operation", "idempotency_key"], name="customer_contact_command_uq"
            )
        ]

    def __str__(self):
        return f"CustomerContactCommand:{self.pk}"


class ApplicationCustomerCompanyReference(models.Model):
    application = models.ForeignKey(
        "ProjectInitiationRequest", on_delete=models.PROTECT, related_name="company_references"
    )
    company = models.ForeignKey(
        "CustomerCompany", on_delete=models.PROTECT, related_name="application_references"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["application", "company"], name="application_customer_company_uq"
            )
        ]

    def __str__(self):
        return f"ApplicationCustomerCompanyReference:{self.pk}"
