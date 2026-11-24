import pytest
from tests.test_finance_1030_cash import finance as finance

from modules.annotation import services

pytestmark = pytest.mark.django_db


def test_project_category_skips_finance_scope_queries(finance, monkeypatch):
    def unexpected(*_args, **_kwargs):
        raise AssertionError("finance scope must not run for PROJECT work items")

    monkeypatch.setattr("modules.iam.services.require_finance_workspace", unexpected)
    monkeypatch.setattr(
        "modules.annotation.use_cases.billing_finance_scope.single_billing_work_rows", unexpected
    )
    monkeypatch.setattr(
        "modules.annotation.use_cases.billing_applications.scoped_application_rows", unexpected
    )

    result = services.project_work_items(finance, category="PROJECT", offset=10, limit=10)

    assert result["items"] == []
