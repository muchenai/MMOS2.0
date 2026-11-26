from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Permission
from ninja.testing import TestClient

from modules.annotation import services
from modules.annotation.api import router
from modules.annotation.models import Project

pytestmark = pytest.mark.django_db


def test_projects_accepts_repeated_filter_values_and_keeps_legacy_scalars(monkeypatch):
    actor = SimpleNamespace(is_active=True)
    captured = {}

    def fake_projects(received_actor, **query):
        captured.update(query)
        return {"count": 0, "items": []}

    monkeypatch.setattr(services, "projects", fake_projects)
    response = TestClient(router).get(
        "/projects?statuses=TRIAL&statuses=OPERATING&customer_ids=11&customer_ids=12"
        "&pm_ids=21&pm_ids=22&risk_levels=高&risk_levels=中"
        "&confidentiality_levels=内部&confidentiality_levels=公开"
        "&invoice_statuses=PARTIAL&invoice_statuses=INVOICED"
        "&receipt_statuses=UNPAID&receipt_statuses=PAID",
        auth=actor,
    )

    assert response.status_code == 200
    assert captured["statuses"] == ["TRIAL", "OPERATING"]
    assert captured["customer_ids"] == [11, 12]
    assert captured["pm_ids"] == [21, 22]
    assert captured["risk_levels"] == ["高", "中"]
    assert captured["confidentiality_levels"] == ["内部", "公开"]
    assert captured["invoice_statuses"] == ["PARTIAL", "INVOICED"]
    assert captured["receipt_statuses"] == ["UNPAID", "PAID"]


def test_projects_keeps_single_value_query_compatibility(monkeypatch):
    actor = SimpleNamespace(is_active=True)
    captured = {}

    monkeypatch.setattr(
        services,
        "projects",
        lambda received_actor, **query: captured.update(query) or {"count": 0, "items": []},
    )
    response = TestClient(router).get(
        "/projects?status=TRIAL&customer_id=11&pm_id=21&risk_level=高"
        "&confidentiality_level=内部&invoice_status=PARTIAL&receipt_status=PAID",
        auth=actor,
    )

    assert response.status_code == 200
    assert captured["status"] == "TRIAL"
    assert captured["customer_id"] == 11
    assert captured["pm_id"] == 21
    assert captured["risk_level"] == "高"
    assert captured["confidentiality_level"] == "内部"
    assert captured["invoice_status"] == "PARTIAL"
    assert captured["receipt_status"] == "PAID"


def test_project_filters_union_within_field_and_intersect_across_fields(output_fixture):
    f = output_fixture
    f.actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_project"),
        Permission.objects.get(
            content_type__app_label="annotation", codename="manage_all_projects"
        ),
    )
    f.project.status = "TRIAL"
    f.project.is_legacy = False
    f.project.project_origin = "HISTORICAL_IMPORT"
    f.project.save(update_fields=["status", "is_legacy", "project_origin"])
    operating = Project.objects.create(
        project_code="FILTER-OPERATING",
        project_name="进行中项目",
        customer=f.project.customer,
        pm=f.person,
        status="OPERATING",
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )
    Project.objects.create(
        project_code="FILTER-PAUSED",
        project_name="暂停项目",
        customer=f.project.customer,
        pm=f.person,
        status="PAUSED",
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )

    result = services.projects(
        f.actor,
        statuses=["TRIAL", "OPERATING"],
        customer_ids=[f.project.customer_id],
    )

    assert result["count"] == 2
    assert {item["project_id"] for item in result["items"]} == {f.project.pk, operating.pk}
