from django.conf import settings
from django.db import models


class ImmutableEvents(models.QuerySet):
    def update(self, **kwargs):
        raise ValueError("Business operations are immutable")

    def delete(self):
        raise ValueError("Business operations are immutable")


class BusinessOperation(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True)
    action = models.CharField(max_length=64)
    object_type = models.CharField(max_length=32)
    object_id = models.BigIntegerField()
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    reason = models.CharField(max_length=1000, blank=True)
    request_id = models.UUIDField(null=True)
    command_id = models.CharField(max_length=100, blank=True)
    execution_id = models.UUIDField(null=True)
    grant_id = models.UUIDField(null=True)
    client_source = models.CharField(max_length=16, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    objects = ImmutableEvents.as_manager()

    class Meta:
        indexes = [
            models.Index(fields=["object_type", "object_id", "id"], name="business_object_idx")
        ]

    def __str__(self):
        return f"BusinessOperation:{self.pk}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Business operations are immutable")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Business operations are immutable")
