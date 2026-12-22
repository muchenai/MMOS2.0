import uuid

from django.conf import settings
from django.db import models


class CliDeviceRequest(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    instance_id = models.CharField(max_length=128, default="")
    device_name = models.CharField(max_length=100)
    verification_code = models.CharField(max_length=12)
    secret_hash = models.CharField(max_length=64)
    scopes = models.JSONField(default=list)
    status = models.CharField(max_length=16, default="PENDING")
    expires_at = models.DateTimeField()
    last_polled_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    grant = models.OneToOneField("CliGrant", null=True, on_delete=models.PROTECT)

    def __str__(self):
        return f"CliDeviceRequest:{self.pk}"


class CliGrant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    identity = models.ForeignKey("FeishuIdentity", on_delete=models.PROTECT)
    auth_version = models.PositiveIntegerField()
    instance_id = models.CharField(max_length=128, default="")
    device_name = models.CharField(max_length=100)
    scopes = models.JSONField(default=list)
    high_risk_confirmed_at = models.DateTimeField(null=True)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"CliGrant:{self.pk}"


class CliCredential(models.Model):
    grant = models.ForeignKey(CliGrant, on_delete=models.PROTECT)
    token_hash = models.CharField(max_length=64, unique=True)
    kind = models.CharField(max_length=8)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True)

    def __str__(self):
        return f"CliCredential:{self.pk}"
