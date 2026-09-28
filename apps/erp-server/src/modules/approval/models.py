"""所属模块数据；历史 JSON 骨架仅保留存量结构，不代表业务实现完成。"""

from django.db import models


class ApprovalDefinition(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "approval_definition"

    def __str__(self):
        return f"ApprovalDefinition:{self.pk}"


class ApprovalInstance(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    approval_type = models.CharField(max_length=64, blank=True)
    object_type = models.CharField(max_length=64, blank=True)
    object_id = models.BigIntegerField(null=True, blank=True)
    current_round = models.PositiveIntegerField(default=0)
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "approval_instance"
        constraints = [
            models.UniqueConstraint(
                fields=["approval_type", "object_type", "object_id"],
                condition=models.Q(object_id__isnull=False),
                name="approval_instance_business_object_uq",
            )
        ]

    def __str__(self):
        return f"ApprovalInstance:{self.pk}"


class ApprovalTask(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    instance = models.ForeignKey(
        ApprovalInstance, null=True, blank=True, on_delete=models.PROTECT, related_name="tasks"
    )
    initiator = models.ForeignKey(
        "iam.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="initiated_approval_tasks",
    )
    handled_by = models.ForeignKey(
        "iam.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="handled_approval_tasks",
    )
    round = models.PositiveIntegerField(default=0)
    handled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "approval_task"
        constraints = [
            models.UniqueConstraint(
                fields=["instance", "round"],
                condition=models.Q(instance__isnull=False),
                name="approval_task_instance_round_uq",
            )
        ]

    def __str__(self):
        return f"ApprovalTask:{self.pk}"


class ApprovalAction(models.Model):
    id = models.BigAutoField(primary_key=True)
    status = models.CharField(max_length=32, default="ACTIVE")
    details = models.JSONField(default=dict, blank=True)
    instance = models.ForeignKey(
        ApprovalInstance,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="actions",
    )
    actor = models.ForeignKey(
        "iam.User", null=True, blank=True, on_delete=models.PROTECT, related_name="approval_actions"
    )
    decision = models.CharField(max_length=32, blank=True)
    reason = models.TextField(blank=True)
    round = models.PositiveIntegerField(default=0)
    application_version = models.PositiveIntegerField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "approval_action"
        constraints = [
            models.UniqueConstraint(
                fields=["instance", "round"],
                condition=models.Q(instance__isnull=False),
                name="approval_action_instance_round_uq",
            )
        ]

    def __str__(self):
        return f"ApprovalAction:{self.pk}"
