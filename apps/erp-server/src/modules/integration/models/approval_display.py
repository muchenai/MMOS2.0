"""Disposable read projection; never an execution evidence or HR command input."""

from django.db import models


class ApprovalDisplayMetadata(models.Model):
    config = models.ForeignKey("integration.FeishuSyncConfig", on_delete=models.PROTECT)
    config_version = models.PositiveIntegerField()
    instance_code = models.CharField(max_length=128)
    approval_code = models.CharField(max_length=128)
    source_event = models.ForeignKey(
        "integration.IntegrationInboxEvent", null=True, blank=True, on_delete=models.PROTECT
    )
    source_event_version = models.PositiveBigIntegerField(default=0)
    outing_fields = models.JSONField(default=dict, blank=True)
    serial_number = models.CharField(max_length=64, null=True, blank=True)
    person_mapping = models.ForeignKey(
        "integration.FeishuPersonMapping", null=True, blank=True, on_delete=models.SET_NULL
    )
    mapping_version = models.PositiveIntegerField(null=True, blank=True)
    # 仅展示参考：严格匹配失败时留存飞书原单主体姓名与工号，绝不用于自动绑定主库。
    subject_ref_name = models.CharField(max_length=128, blank=True, default="")
    subject_ref_employee_no = models.CharField(max_length=64, blank=True, default="")
    unmatched_reason_code = models.CharField(max_length=64, blank=True, default="")
    effective_at = models.DateTimeField(null=True, blank=True)
    target_department = models.ForeignKey(
        "organization.Organization", null=True, blank=True, on_delete=models.PROTECT
    )
    target_position = models.ForeignKey(
        "organization.Position", null=True, blank=True, on_delete=models.PROTECT
    )
    status = models.CharField(max_length=16, default="NOT_READ")
    error_code = models.CharField(max_length=64, blank=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    lease_until = models.DateTimeField(null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "feishu_approval_display_metadata"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["config", "instance_code"], name="approval_display_instance_uq"
            ),
        ]

    def __str__(self):
        return f"ApprovalDisplayMetadata:{self.pk}"
