from django.db import models


class ProjectNotification(models.Model):
    project = models.ForeignKey("annotation.Project", on_delete=models.PROTECT)
    event = models.CharField(max_length=32)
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
    updated_by = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "project_output_configuration"

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"


class ProjectOutputConfigurationEvent(models.Model):
    configuration = models.ForeignKey(ProjectOutputConfiguration, on_delete=models.PROTECT)
    actor = models.ForeignKey("iam.User", on_delete=models.PROTECT)
    before_url = models.URLField(max_length=2000, blank=True)
    after_url = models.URLField(max_length=2000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "project_output_configuration_event"

    def __str__(self):
        return f"{type(self).__name__}:{self.pk}"
