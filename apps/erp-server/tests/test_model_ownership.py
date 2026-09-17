"""检出错放模型、重复注册、字段丢失及历史迁移改写。"""

import hashlib
from pathlib import Path

import pytest
from django.apps import apps
from django.db.migrations.state import ModelState
from django.db.migrations.writer import MigrationWriter
from tests.architecture.ownership_manifest import BASELINE, OWNERSHIP


@pytest.mark.parametrize("old_name", OWNERSHIP)
def test_owned_model_preserves_storage_contract(old_name):
    expected = OWNERSHIP[old_name]
    registered = list(apps.get_app_config(expected["app"]).get_models())
    model = next((m for m in registered if m.__name__ == expected["name"]), None)
    assert model is not None, f"{old_name} must be owned by {expected['app']}"
    assert model._meta.db_table == expected["table"]
    assert [m for m in apps.get_models() if m._meta.db_table == expected["table"]] == [model]
    assert MigrationWriter.serialize(ModelState.from_model(model).fields)[0] == expected["state"]


def test_historical_migrations_are_unchanged():
    root = Path(__file__).resolve().parents[3]
    for item in BASELINE["migrations"]:
        # CRLF/LF conversion is Git's normal checkout behavior, not a migration edit.
        contents = (root / item["path"]).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(contents).hexdigest() == item["hash"], item["path"]


def test_active_login_identity_remains_separate():
    active = apps.get_model("iam", "FeishuIdentity")
    assert active._meta.db_table == "iam_feishuidentity"
    assert {"app_id", "tenant_key", "open_id", "employee_no"} <= {
        field.name for field in active._meta.fields
    }


@pytest.mark.parametrize(
    "old_name", [name for name, item in OWNERSHIP.items() if "details" in item["state"]]
)
def test_legacy_model_display_does_not_expose_json(old_name):
    expected = OWNERSHIP[old_name]
    model = apps.get_model(expected["app"], expected["name"])
    row = model(pk=123, details={"secret": "never-display"})
    assert str(row) == f"{expected['name']}:123"
