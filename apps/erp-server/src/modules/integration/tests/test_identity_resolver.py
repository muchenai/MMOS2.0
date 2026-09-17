import pytest

from modules.integration.feishu.contact_client import FeishuContactClient
from modules.integration.feishu.identity_resolver import resolve_employee_no


def test_resolve_employee_no_from_contact():
    assert resolve_employee_no("ou-1", lambda _: {"employee_no": "E-001"}) == "E-001"


def test_missing_employee_no_requires_manual_review():
    with pytest.raises(ValueError, match="employee_no_missing"):
        resolve_employee_no("ou-1", lambda _: {"name": "张三"})


def test_contact_error_is_not_replaced_by_name_fallback():
    with pytest.raises(ValueError, match="identity_lookup_failed"):
        resolve_employee_no("ou-1", lambda _: (_ for _ in ()).throw(RuntimeError()))


def test_default_lookup_uses_tenant_contact_client(monkeypatch):
    seen = {}

    def fake_fetch(self, user_id, user_id_type=None):
        seen["user_id"] = user_id
        return {
            "user_id": "u-1",
            "open_id": user_id,
            "union_id": "on-1",
            "employee_no": "E-001",
        }

    monkeypatch.setattr(FeishuContactClient, "fetch_contact", fake_fetch)
    assert resolve_employee_no("ou_1") == "E-001"
    assert seen["user_id"] == "ou_1"
