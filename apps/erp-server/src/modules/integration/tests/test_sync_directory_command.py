from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from modules.integration.feishu.contact_client import FeishuContactClient
from modules.integration.management.commands import sync_feishu_directory


def test_command_imports_completed_snapshot(settings, monkeypatch):
    records = [
        {"open_id": "ou_1", "employee_no": "E-1", "name": "甲", "status": "ACTIVE"},
        {"open_id": "ou_2", "employee_no": "", "name": "无工号", "status": "ACTIVE"},
    ]
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-a"]
    settings.FEISHU_CLIENT_ID = "cli-test"
    monkeypatch.setattr(FeishuContactClient, "list_directory_users", lambda self: records)
    captured = {}

    def fake_import(rows):
        captured["rows"] = rows
        return {
            "created": 1,
            "updated": 0,
            "unchanged": 0,
            "skipped_without_employee_no": 1,
            "skipped_invalid": 0,
        }

    monkeypatch.setattr(sync_feishu_directory, "import_directory_people", fake_import)
    out = StringIO()
    call_command("sync_feishu_directory", stdout=out)
    assert captured["rows"] == records
    assert "seen=2" in out.getvalue()
    assert "created=1" in out.getvalue()
    assert "skipped_without_employee_no=1" in out.getvalue()


def test_command_refuses_ambiguous_tenant(settings):
    settings.FEISHU_ALLOWED_TENANT_KEYS = []
    with pytest.raises(CommandError, match="一个飞书租户"):
        call_command("sync_feishu_directory")
