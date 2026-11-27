"""Durable evidence from the Feishu attendance API for one person and month."""

from django.db import models


class FeishuPersonalAttendanceRead(models.Model):
    class State(models.TextChoices):
        SUCCESS = "SUCCESS", "读取成功"
        FAILED = "FAILED", "读取失败"

    class ReadMode(models.TextChoices):
        MANUAL = "MANUAL", "人工读取"
        PREVIOUS_MONTH = "PREVIOUS_MONTH", "上月批量读取"
        REREAD = "REREAD", "历史重读"

    id = models.BigAutoField(primary_key=True)
    person = models.ForeignKey(
        "hr.Person", on_delete=models.PROTECT, related_name="feishu_personal_attendance_reads"
    )
    month = models.DateField()
    source_user_id = models.CharField(max_length=128, blank=True, default="")
    source_employee_type = models.CharField(max_length=32, default="employee_id")
    read_mode = models.CharField(max_length=24, choices=ReadMode.choices, default=ReadMode.MANUAL)
    state = models.CharField(max_length=16, choices=State.choices)
    daily = models.JSONField(default=list, blank=True)
    total_hours = models.CharField(max_length=32, blank=True, default="")
    total_days = models.CharField(max_length=32, blank=True, default="")
    source_snapshot = models.JSONField(default=dict, blank=True)
    mapping = models.JSONField(default=dict, blank=True)
    failure_reason = models.CharField(max_length=128, blank=True, default="")
    attempted_at = models.DateTimeField()
    read_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "feishu_personal_attendance_read"
        default_permissions = ()
        indexes = [
            models.Index(
                fields=["person", "month", "-attempted_at"],
                name="fsp_att_person_month_idx",
            ),
            models.Index(fields=["state", "attempted_at"], name="fsp_att_state_attempt_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(month__day=1), name="feishu_personal_attendance_month_first"
            ),
            models.CheckConstraint(
                condition=models.Q(version__gte=1), name="feishu_personal_attendance_version_valid"
            ),
        ]

    def __str__(self):
        return f"FeishuPersonalAttendanceRead:{self.pk}"
