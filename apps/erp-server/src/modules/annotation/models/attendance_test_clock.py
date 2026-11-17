from django.conf import settings
from django.db import models


class AttendanceTestClock(models.Model):
    """Test-only singleton; expiry and modification timestamps use the real clock."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    frozen_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    revision = models.PositiveBigIntegerField(default=0)
    changed_at = models.DateTimeField(null=True, blank=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT
    )

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=models.Q(id=1), name="attendance_clock_singleton"),
            models.CheckConstraint(
                condition=(
                    models.Q(frozen_at__isnull=True, expires_at__isnull=True)
                    | models.Q(frozen_at__isnull=False, expires_at__isnull=False)
                ),
                name="attendance_clock_time_pair",
            ),
        ]

    def __str__(self):
        return f"AttendanceTestClock:{self.revision}"
