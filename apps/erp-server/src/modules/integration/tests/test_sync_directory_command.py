import pytest
from django.core.management import call_command
from django.core.management.base import CommandError


def test_command_refuses_direct_write_after_review_flow_enabled(settings):
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-a"]
    settings.FEISHU_CLIENT_ID = "cli-test"
    with pytest.raises(CommandError, match="预览"):
        call_command("sync_feishu_directory")


def test_command_refuses_ambiguous_tenant(settings):
    settings.FEISHU_ALLOWED_TENANT_KEYS = []
    with pytest.raises(CommandError, match="一个飞书租户"):
        call_command("sync_feishu_directory")
