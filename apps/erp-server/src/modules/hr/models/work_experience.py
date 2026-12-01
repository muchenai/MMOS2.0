from django.db import models
from django.db.models import Q


class WorkExperienceJob(models.Model):
    """A durable, one-shot extraction intent for one candidate or master record."""

    class State(models.TextChoices):
        PENDING = "PENDING", "待处理"
        RUNNING = "RUNNING", "处理进行中"
        GENERATED = "GENERATED", "已生成"
        EMPTY = "EMPTY", "已完成，摘要为空"
        FAILED = "FAILED", "读取或识别失败"
        SKIPPED = "SKIPPED", "已跳过"

    candidate = models.OneToOneField(
        "hr.Candidate",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="work_experience_job",
    )
    person = models.OneToOneField(
        "hr.Person",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="work_experience_job",
    )
    attachment_fingerprint = models.CharField(max_length=64, blank=True, default="")
    state = models.CharField(max_length=12, choices=State.choices, default=State.PENDING)
    reason = models.CharField(max_length=64, blank=True, default="")
    attempts = models.PositiveSmallIntegerField(default=0)
    available_at = models.DateTimeField(null=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(candidate__isnull=False, person__isnull=True)
                | Q(candidate__isnull=True, person__isnull=False),
                name="hr_work_experience_one_subject",
            )
        ]

    def __str__(self):
        return f"WorkExperienceJob:{self.pk}"
