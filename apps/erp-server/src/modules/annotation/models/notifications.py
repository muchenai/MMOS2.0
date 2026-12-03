from django.db import models


class ProjectNotification(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    event = models.CharField(max_length=32)
    source_key = models.CharField(max_length=128, null=True, blank=True, unique=True)
    reason = models.CharField(max_length=2000, blank=True)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "project_notification"
        ordering = ["-id"]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProjectNotificationRead(models.Model):
    notification = models.ForeignKey(
        ProjectNotification, on_delete=models.CASCADE, related_name="reads"
    )
    user = models.ForeignKey("iam.User", on_delete=models.CASCADE)
    read_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "project_notification_read"
        constraints = [
            models.UniqueConstraint(fields=["notification", "user"], name="project_notice_user_uq")
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProjectOutputConfiguration(models.Model):
    project = models.OneToOneField("annotation.Project", on_delete=models.PROTECT)
    table_url = models.URLField(max_length=2000, blank=True)
    version = models.PositiveIntegerField(default=1)
    quantity_basis = models.CharField(
        max_length=16, choices=[("OUTPUT", "产出量"), ("EFFECTIVE", "有效产量")], default="OUTPUT"
    )
    metric_version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    kind = models.CharField(max_length=16, default="FEISHU")
    source_status = models.CharField(max_length=32, default="NEEDS_VALIDATION")
    logical_source_id = models.CharField(max_length=64, blank=True)
    locator = models.JSONField(default=dict, blank=True)
    field_mapping = models.JSONField(default=dict, blank=True)
    present_columns = models.JSONField(default=list, blank=True)
    missing_columns = models.JSONField(default=list, blank=True)
    file = models.ForeignKey(
        "integration.FileObject", null=True, blank=True, on_delete=models.PROTECT
    )
    file_name = models.CharField(max_length=255, blank=True)
    file_checksum = models.CharField(max_length=64, blank=True)
    sheet_name = models.CharField(max_length=255, blank=True)
    validated_at = models.DateTimeField(null=True, blank=True)
    sync_effective_from = models.DateField(null=True, blank=True)
    validation_token = models.CharField(max_length=64, blank=True)
    validation_expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "project_output_configuration"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity_basis__in=["OUTPUT", "EFFECTIVE"]),
                name="output_metric_quantity_basis_valid",
            )
        ]

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProjectOutputConfigurationEvent(models.Model):
    configuration = models.ForeignKey(ProjectOutputConfiguration, on_delete=models.PROTECT)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    before_state = models.JSONField(default=dict, blank=True)
    after_state = models.JSONField(default=dict, blank=True)
    source_version = models.PositiveIntegerField(null=True, blank=True)
    before_url = models.URLField(max_length=2000, blank=True)
    after_url = models.URLField(max_length=2000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "project_output_configuration_event"

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"
