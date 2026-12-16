"""Durable sync state for MMOS 2.0 Project -> Feishu 1.0 Project Master Bitable."""

from __future__ import annotations

import uuid

from django.db import models


class ProjectFeishuMasterSync(models.Model):
    """记录 MMOS 2.0 项目向飞书 1.0「项目主库」单向同步的映射、幂等键与补偿状态。"""

    class Status(models.TextChoices):
        PENDING = "PENDING", "待同步"
        RUNNING = "RUNNING", "同步中"
        SUCCEEDED = "SUCCEEDED", "已同步"
        FAILED = "FAILED", "同步失败"
        SKIPPED = "SKIPPED", "已跳过"

    project = models.OneToOneField(
        "annotation.Project",
        on_delete=models.CASCADE,
        related_name="feishu_master_sync",
    )
    external_record_id = models.CharField(max_length=128, blank=True, db_index=True)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    client_token = models.UUIDField(default=uuid.uuid4)
    last_payload_hash = models.CharField(max_length=64, blank=True)
    attempt_count = models.PositiveIntegerField(default=0)
    last_error_code = models.CharField(max_length=64, blank=True)
    last_error_message = models.CharField(max_length=1000, blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "project_feishu_master_sync"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    status__in=["PENDING", "RUNNING", "SUCCEEDED", "FAILED", "SKIPPED"]
                ),
                name="project_feishu_master_sync_status_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "updated_at"], name="proj_fms_status_upd_idx"),
        ]

    def __str__(self) -> str:
        return f"ProjectFeishuMasterSync:{self.project_id}:{self.status}"
