"""Stable external output categories and frozen registry/reclassification state."""

from uuid import uuid4

from django.db import models


class OutputPersonType(models.Model):
    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=64)
    billing_key = models.CharField(max_length=32, unique=True)
    enabled = models.BooleanField(default=True)
    notes = models.TextField(blank=True)
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "output_person_type"
        permissions = [("configure_output_person_types", "配置产出人员类型")]

    def __str__(self):
        return self.name


class OutputPersonTypeAlias(models.Model):
    type = models.ForeignKey(OutputPersonType, on_delete=models.PROTECT, related_name="aliases")
    normalized = models.CharField(max_length=384, unique=True)
    value = models.CharField(max_length=128)
    enabled = models.BooleanField(default=True)

    class Meta:
        db_table = "output_person_type_alias"

    def __str__(self):
        return self.value


class OutputPersonTypeRegistry(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = "output_person_type_registry"
        constraints = [
            models.CheckConstraint(condition=models.Q(id=1), name="output_type_singleton")
        ]

    def __str__(self):
        return f"OutputPersonTypeRegistry:{self.version}"


class OutputPersonTypeRegistryRevision(models.Model):
    version = models.PositiveIntegerField(unique=True)
    snapshot = models.JSONField(default=dict)
    actor = models.ForeignKey("iam.User", null=True, blank=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "output_person_type_registry_revision"

    def __str__(self):
        return f"OutputPersonTypeRegistryRevision:{self.version}"


class OutputPersonTypeReclassification(models.Model):
    class Status(models.TextChoices):
        PREVIEW = "PREVIEW"
        APPLIED = "APPLIED"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    date_from = models.DateField(null=True, blank=True)
    date_to = models.DateField(null=True, blank=True)
    registry_snapshot = models.JSONField(default=dict)
    source_version = models.PositiveIntegerField()
    logical_source_id = models.CharField(max_length=64)
    fingerprint = models.CharField(max_length=64)
    preview = models.JSONField(default=dict)
    result = models.JSONField(default=dict)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PREVIEW)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    confirmed_at = models.DateTimeField(null=True, blank=True)
    idempotency_key = models.UUIDField(null=True, blank=True, unique=True)

    class Meta:
        db_table = "output_person_type_reclassification"

    def __str__(self):
        return f"OutputPersonTypeReclassification:{self.pk}"
