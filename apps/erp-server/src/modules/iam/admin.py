from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.db import transaction

from modules.organization.services import lock_structure_mutation

from .models import FeishuIdentity, LoginGrant, User
from .services import disable_access


@admin.register(User)
class ErpUserAdmin(UserAdmin):
    @transaction.atomic
    def save_model(self, request, obj, form, change):
        lock_structure_mutation()
        super().save_model(request, obj, form, change)

    @transaction.atomic
    def delete_model(self, request, obj):
        lock_structure_mutation()
        super().delete_model(request, obj)

    @transaction.atomic
    def delete_queryset(self, request, queryset):
        lock_structure_mutation()
        super().delete_queryset(request, queryset)


@admin.register(LoginGrant)
class LoginGrantAdmin(admin.ModelAdmin):
    list_display = ("id", "display_name", "employee_no", "is_active")
    readonly_fields = (
        "user",
        "tenant_key",
        "employee_no",
        "display_name",
        "is_active",
        "created_at",
        "updated_at",
    )
    actions = ["disable_selected"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(description="停用所选访问授权并撤销登录会话")
    def disable_selected(self, request, queryset):
        for grant in queryset:
            disable_access(user_id=grant.user_id, actor=request.user)


@admin.register(FeishuIdentity)
class FeishuIdentityAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "is_active", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
