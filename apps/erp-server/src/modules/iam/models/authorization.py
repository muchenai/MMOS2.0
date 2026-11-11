from django.db import models
from django.db.models import Q

from ..finance_field_catalog import FINANCE_MODEL_PERMISSIONS


class RoleProfile(models.Model):
    group = models.OneToOneField("auth.Group", on_delete=models.PROTECT)
    description = models.CharField(max_length=1000, blank=True)
    is_active = models.BooleanField(default=True)
    permissions = models.ManyToManyField("auth.Permission", blank=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        permissions = [
            ("view_permission_management", "查看权限配置及历史授权"),
            ("view_system_status", "查看系统运行状态"),
            ("diagnose_object_permissions", "诊断对象操作权限（仅超级管理员）"),
            *FINANCE_MODEL_PERMISSIONS,
        ]

    def __str__(self):
        return str(self.group)


class AuthorizationRevision(models.Model):
    version = models.PositiveBigIntegerField(default=0)

    def __str__(self):
        return f"AuthorizationRevision:{self.version}"


class BusinessPermissionCutover(models.Model):
    class Mode(models.TextChoices):
        LEGACY = "LEGACY", "Legacy"
        GRANULAR = "GRANULAR", "Granular"

    mode = models.CharField(max_length=8, choices=Mode.choices, default=Mode.LEGACY)
    batch_id = models.UUIDField(null=True, blank=True, unique=True)
    preview_digest = models.CharField(max_length=64, blank=True)
    applied_revision = models.PositiveBigIntegerField(null=True, blank=True)
    mapping = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="iam_business_cutover_singleton"),
            models.CheckConstraint(
                condition=Q(mode__in=["LEGACY", "GRANULAR"]), name="iam_business_cutover_mode"
            ),
        ]

    def __str__(self):
        return f"BusinessPermissionCutover:{self.mode}"


class AuthorizationBinding(models.Model):
    is_legacy_source = models.BooleanField(default=False)
    role = models.ForeignKey(RoleProfile, on_delete=models.PROTECT)
    target_type = models.CharField(max_length=32)
    department = models.ForeignKey(
        "organization.Organization", null=True, blank=True, on_delete=models.PROTECT
    )
    position = models.ForeignKey(
        "organization.Position", null=True, blank=True, on_delete=models.PROTECT
    )
    person = models.ForeignKey("hr.Person", null=True, blank=True, on_delete=models.PROTECT)
    include_descendants = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    valid_from = models.DateTimeField(null=True, blank=True)
    valid_until = models.DateTimeField(null=True, blank=True)
    reason = models.CharField(max_length=1000)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(
                        target_type="department",
                        department__isnull=False,
                        position__isnull=True,
                        person__isnull=True,
                    )
                    | Q(
                        target_type="position",
                        department__isnull=True,
                        position__isnull=False,
                        person__isnull=True,
                    )
                    | Q(
                        target_type="department_position",
                        department__isnull=False,
                        position__isnull=False,
                        person__isnull=True,
                    )
                    | Q(
                        target_type="person",
                        department__isnull=True,
                        position__isnull=True,
                        person__isnull=False,
                    )
                ),
                name="iam_binding_target_shape",
            ),
            models.CheckConstraint(
                condition=Q(valid_from__isnull=True)
                | Q(valid_until__isnull=True)
                | Q(valid_until__gt=models.F("valid_from")),
                name="iam_binding_valid_period",
            ),
        ]

    def __str__(self):
        return f"AuthorizationBinding:{self.pk}"


class PermissionScope(models.Model):
    is_legacy_source = models.BooleanField(default=False)
    binding = models.ForeignKey(
        AuthorizationBinding, null=True, blank=True, on_delete=models.CASCADE, related_name="scopes"
    )
    person = models.ForeignKey("hr.Person", null=True, blank=True, on_delete=models.PROTECT)
    permission = models.ForeignKey("auth.Permission", on_delete=models.PROTECT)
    effect = models.CharField(max_length=8, default="allow")
    scope = models.CharField(max_length=32)
    departments = models.ManyToManyField("organization.Organization", blank=True)
    people = models.ManyToManyField("hr.Person", blank=True, related_name="+")
    is_active = models.BooleanField(default=True)
    valid_from = models.DateTimeField(null=True, blank=True)
    valid_until = models.DateTimeField(null=True, blank=True)
    reason = models.CharField(max_length=1000, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(binding__isnull=False, person__isnull=True, effect="allow")
                    | Q(
                        binding__isnull=True,
                        person__isnull=False,
                        effect__in=["allow", "deny"],
                    )
                ),
                name="iam_scope_owner_shape",
            ),
            models.UniqueConstraint(
                fields=["binding", "permission"], name="iam_binding_permission_unique"
            ),
            models.CheckConstraint(
                condition=Q(valid_from__isnull=True)
                | Q(valid_until__isnull=True)
                | Q(valid_until__gt=models.F("valid_from")),
                name="iam_scope_valid_period",
            ),
            models.CheckConstraint(
                condition=Q(
                    scope__in=[
                        "assigned",
                        "self",
                        "department",
                        "department_tree",
                        "departments",
                        "people",
                        "all",
                    ]
                ),
                name="iam_scope_known",
            ),
        ]

    def __str__(self):
        return f"PermissionScope:{self.pk}"


class ProjectAuthorizationPolicy(models.Model):
    department = models.ForeignKey("organization.Organization", on_delete=models.PROTECT)
    role = models.ForeignKey(RoleProfile, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="iam_project_policy_singleton")
        ]

    def __str__(self):
        return f"ProjectAuthorizationPolicy:{self.pk}"
