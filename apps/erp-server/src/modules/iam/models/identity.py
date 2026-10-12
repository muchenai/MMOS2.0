from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Django 授权主体；员工无需维护登录密码。"""

    auth_version = models.PositiveIntegerField(default=1)
    is_integration_principal = models.BooleanField(default=False)

    class Meta(AbstractUser.Meta):
        constraints = [
            models.CheckConstraint(
                condition=models.Q(is_integration_principal=False)
                | models.Q(is_staff=False, is_superuser=False, password__startswith="!"),
                name="iam_principal_noninteractive",
            )
        ]


class LoginGrant(models.Model):
    """Feishu login authorization, provisioned from a validated directory snapshot."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    tenant_key = models.CharField(max_length=128)
    employee_no = models.CharField(max_length=64)
    display_name = models.CharField(max_length=128)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant_key", "employee_no"], name="iam_grant_employee_uq"
            )
        ]

    def __str__(self):
        return f"LoginGrant:{self.pk}"


class FeishuIdentity(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    app_id = models.CharField(max_length=64)
    tenant_key = models.CharField(max_length=128)
    open_id = models.CharField(max_length=128)
    union_id = models.CharField(max_length=128, blank=True)
    feishu_user_id = models.CharField(max_length=128, blank=True)
    employee_no = models.CharField(max_length=64)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["app_id", "tenant_key", "open_id"], name="iam_feishu_external_uq"
            ),
            models.UniqueConstraint(
                fields=["app_id", "tenant_key", "user"], name="iam_feishu_user_uq"
            ),
        ]

    def __str__(self):
        return f"FeishuIdentity:{self.pk}"


class OAuthAttempt(models.Model):
    """短期登录挑战；state 仅存哈希，verifier 消费即清空。"""

    state_hash = models.CharField(max_length=64, unique=True)
    browser_hash = models.CharField(max_length=64)
    code_verifier = models.CharField(max_length=128)
    return_to = models.CharField(max_length=500)
    expires_at = models.DateTimeField(db_index=True)
    consumed_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"OAuthAttempt:{self.pk}"
