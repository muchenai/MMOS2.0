"""Project-group configuration and durable, single-create requests."""

import uuid

from django.db import models


class ProjectGroupConfiguration(models.Model):
    sync_config = models.OneToOneField("integration.FeishuSyncConfig", on_delete=models.PROTECT)
    enabled = models.BooleanField(default=False)
    # Retained only as historical migration evidence; runtime uses the selections below.
    ceo_person = models.ForeignKey("hr.Person", null=True, on_delete=models.PROTECT)
    pmo_department = models.ForeignKey(
        "organization.Organization", null=True, on_delete=models.PROTECT
    )
    people = models.ManyToManyField("hr.Person", through="ProjectGroupPerson", related_name="+")
    departments = models.ManyToManyField(
        "organization.Organization", through="ProjectGroupDepartment", related_name="+"
    )
    version = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        permissions = [("configure_project_groups", "配置项目飞书群")]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProjectGroupPerson(models.Model):
    configuration = models.ForeignKey(ProjectGroupConfiguration, on_delete=models.CASCADE)
    person = models.ForeignKey("hr.Person", on_delete=models.PROTECT)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["configuration", "person"], name="group_person_uq")
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProjectGroupDepartment(models.Model):
    configuration = models.ForeignKey(ProjectGroupConfiguration, on_delete=models.CASCADE)
    department = models.ForeignKey("organization.Organization", on_delete=models.PROTECT)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["configuration", "department"], name="group_department_uq"
            )
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProjectGroupConfigurationCommand(models.Model):
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    key = models.CharField(max_length=128)
    configuration = models.ForeignKey(ProjectGroupConfiguration, on_delete=models.PROTECT)
    fingerprint = models.CharField(max_length=64)
    result = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["actor", "key"], name="group_config_command_uq")
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProjectGroupRequest(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application_kind = models.CharField(max_length=16)
    application = models.ForeignKey("annotation.ProjectInitiationRequest", on_delete=models.PROTECT)
    approval_round = models.PositiveIntegerField()
    event_id = models.UUIDField(unique=True)
    project = models.OneToOneField("annotation.Project", on_delete=models.PROTECT)
    snapshot = models.JSONField()
    fingerprint = models.CharField(max_length=64)
    state = models.CharField(max_length=16, default="PENDING")
    reason_code = models.CharField(max_length=64, blank=True)
    group_name = models.TextField(blank=True)
    chat_id = models.CharField(max_length=128, blank=True)
    verified_members = models.JSONField(default=list)
    excluded_members = models.JSONField(default=list)
    owner_person_id = models.PositiveBigIntegerField(null=True, blank=True)
    attempt_started_at = models.DateTimeField(null=True)
    lease_until = models.DateTimeField(null=True)
    fence = models.UUIDField(null=True)
    delivery_attempts = models.PositiveIntegerField(default=0)
    delivery_at = models.DateTimeField(null=True)
    delivery_error = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["application_kind", "application", "approval_round"],
                name="group_request_approval_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    state__in=["PENDING", "RUNNING", "SUCCEEDED", "FAILED", "UNKNOWN"]
                ),
                name="group_request_state_valid",
            ),
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"

    @property
    def request_id(self):
        return self.pk
