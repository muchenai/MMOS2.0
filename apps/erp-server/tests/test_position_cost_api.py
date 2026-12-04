import hashlib
from datetime import datetime

import pytest
from django.test import Client

from granular_helpers import create_ready_actor
from modules.iam.models import FeishuIdentity
from modules.payroll.models import PositionCostVersion

pytestmark = pytest.mark.django_db
URL = "/api/v1/payroll/position-costs"


@pytest.fixture
def admin_client(client, settings, tmp_path):
    from modules.organization.models import Organization, Position

    settings.MEDIA_ROOT = str(tmp_path)
    settings.LEGACY_MEDIA_ROOT = str(tmp_path)

    actor, _ = create_ready_actor(settings)
    company = Organization.objects.create(
        organization_code="cost-fixture",
        organization_name="cost-fixture",
        organization_type="COMPANY",
    )
    for index, name in enumerate(("A", "B", "项目经理", "中级项目经理")):
        Position.objects.create(
            position_code=f"cost-fixture-{index}", position_name=name, company=company
        )
    actor.is_superuser = True
    actor.save()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return client


@pytest.mark.parametrize("value", ["", " ", 1, 1.2])
def test_invalid_daily_rejected(admin_client, value):
    response = admin_client.post(
        URL + "/versions",
        data={"position_name": "A", "effective_month": "2026-07", "daily_cost": value},
        content_type="application/json",
    )
    assert response.status_code == 422


def test_extra_fields_rejected(admin_client):
    response = admin_client.post(
        URL + "/versions",
        data={
            "position_name": "A",
            "effective_month": "2026-07",
            "daily_cost": None,
            "unexpected": True,
        },
        content_type="application/json",
    )
    assert response.status_code == 422


def test_utf8_byte_cap(admin_client):
    response = admin_client.post(
        URL + "/import", data={"content": "中" * 400000}, content_type="application/json"
    )
    assert response.status_code == 422


def test_access(client, settings):
    assert client.get(URL).status_code == 401
    actor, _ = create_ready_actor(settings)
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    assert client.get(URL + "?mode=history&search=A").status_code == 403


def test_append_history_precision(admin_client):
    payload = {"position_name": "A", "effective_month": "2026-07", "daily_cost": "182.73"}
    response = admin_client.post(URL + "/versions", data=payload, content_type="application/json")
    assert response.status_code == 200
    row = response.json()
    assert row["hourly_cost"] == "22.84125"
    assert row["hourly_cost_display"] == "22.84"
    assert (
        admin_client.post(URL + "/versions", data=payload, content_type="application/json").json()[
            "id"
        ]
        == row["id"]
    )
    payload["daily_cost"] = "200"
    assert (
        admin_client.post(
            URL + "/versions", data=payload, content_type="application/json"
        ).status_code
        == 409
    )
    assert admin_client.get(URL + "?month=2026-06").json()["total"] == 0
    assert admin_client.get(URL + "?mode=history").json()["total"] == 1


@pytest.mark.parametrize("query", ["mode=bad", "month=2026-13", "limit=101", "offset=-1"])
def test_query_bounds(admin_client, query):
    assert admin_client.get(URL + "?" + query).status_code == 422


def test_utf8_schema_byte_cap():
    from pydantic import ValidationError

    from modules.payroll.schemas import PositionCostImport

    with pytest.raises(ValidationError):
        PositionCostImport(content="中" * 400000)


def test_serialization_ignores_decimal_context():
    from datetime import date
    from decimal import Decimal, localcontext

    from modules.payroll.use_cases.position_cost_maintenance import _row

    item = PositionCostVersion(
        pk=1,
        daily_cost=Decimal("9999999999999999.99"),
        position_name="A",
        effective_month=date(2026, 7, 1),
        source_reference="",
    )
    with localcontext() as context:
        context.prec = 2
        row = _row(item)
        assert row["hourly_cost_display"] == "1250000000000000.00"
        assert row["position_id"] is None
        assert row["version"] == 1
        assert row["change_kind"] == "LEGACY"
        assert row["restores_id"] is None


CSV_HEADER = "生效月份,岗位名称,日成本（元/人天）,小时成本展示值（元/小时）\n"


def test_import_preview_digest_binds_raw_content_and_apply_is_idempotent(admin_client):
    content = CSV_HEADER + "2026-07,A,182.73,22.84\n2026-09,B,,0.00\n"
    preview = admin_client.post(
        URL + "/import", data={"content": content}, content_type="application/json"
    )
    assert preview.status_code == 200
    result = preview.json()
    assert len(result["digest"]) == 64
    assert result["preview"] and result["created_count"] == 2 and result["missing_count"] == 1
    assert not PositionCostVersion.objects.exists()
    for digest in (None, "changed"):
        denied = admin_client.post(
            URL + "/import",
            data={"content": content, "apply": True, "preview_digest": digest},
            content_type="application/json",
        )
        assert denied.status_code == 422
    changed = admin_client.post(
        URL + "/import",
        data={"content": content + "\n", "apply": True, "preview_digest": result["digest"]},
        content_type="application/json",
    )
    assert changed.status_code == 422
    assert not PositionCostVersion.objects.exists()
    payload = {"content": content, "apply": True, "preview_digest": result["digest"]}
    first = admin_client.post(URL + "/import", data=payload, content_type="application/json")
    assert first.status_code == 200
    repeated = admin_client.post(URL + "/import", data=payload, content_type="application/json")
    assert repeated.status_code == 200
    assert repeated.json() == first.json()


def test_import_conflict_does_not_partially_create(admin_client):
    admin_client.post(
        URL + "/versions",
        data={"position_name": "A", "effective_month": "2026-07", "daily_cost": "1"},
        content_type="application/json",
    )
    content = CSV_HEADER + "2026-08,B,2,\n2026-07,A,3,\n"
    response = admin_client.post(
        URL + "/import",
        data={
            "content": content,
            "apply": True,
            "preview_digest": hashlib.sha256(content.encode()).hexdigest(),
        },
        content_type="application/json",
    )
    assert response.status_code == 409
    assert PositionCostVersion.objects.count() == 1


def test_latest_null_pagination_and_history_filters(admin_client):
    for name, month, value in (
        ("A", "2026-07", "10"),
        ("A", "2026-09", None),
        ("B", "2026-07", "0"),
    ):
        if value is None:
            content = CSV_HEADER + f"{month},{name},,\n"
            preview = admin_client.post(
                URL + "/import", data={"content": content}, content_type="application/json"
            )
            response = admin_client.post(
                URL + "/import",
                data={
                    "content": content,
                    "apply": True,
                    "preview_digest": preview.json()["digest"],
                },
                content_type="application/json",
            )
        else:
            response = admin_client.post(
                URL + "/versions",
                data={"position_name": name, "effective_month": month, "daily_cost": value},
                content_type="application/json",
            )
        assert response.status_code == 200
    current = admin_client.get(URL, {"month": "2026-10"}).json()
    assert current["total"] == 2
    assert current["items"][0]["status"] == "missing"
    assert current["items"][0]["hourly_cost"] is None
    assert current["items"][1]["daily_cost"] == "0.00"
    page = admin_client.get(URL, {"month": "2026-10", "offset": 1, "limit": 1}).json()
    assert page["total"] == 2 and [r["position_name"] for r in page["items"]] == ["B"]
    assert admin_client.get(URL, {"mode": "history", "month": "2026-09"}).json()["total"] == 1
    assert admin_client.get(URL, {"mode": "history", "search": "A"}).json()["total"] == 2


def test_current_month_defaults_to_beijing(admin_client, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            assert str(tz) == "Asia/Shanghai"
            return cls(2026, 10, 1, tzinfo=tz)

    monkeypatch.setattr("modules.payroll.use_cases.position_cost_maintenance.datetime", Clock)
    assert admin_client.get(URL).json()["month"] == "2026-10"
    assert admin_client.get(URL, {"mode": "history"}).json()["month"] is None


def test_cost_write_requires_csrf(admin_client, settings):
    protected = Client(enforce_csrf_checks=True)
    protected.cookies = admin_client.cookies.copy()
    assert protected.get("/api/v1/iam/session").status_code == 200
    payload = {"position_name": "A", "effective_month": "2026-07", "daily_cost": "1"}
    assert (
        protected.post(URL + "/versions", data=payload, content_type="application/json").status_code
        == 403
    )
    csrf = protected.cookies[settings.CSRF_COOKIE_NAME].value
    assert (
        protected.post(
            URL + "/versions", data=payload, content_type="application/json", HTTP_X_CSRFTOKEN=csrf
        ).status_code
        == 200
    )


def test_cost_capability_matches_fresh_authorization(admin_client):
    from modules.iam.models import User
    from modules.payroll.services import can_manage_position_costs

    assert admin_client.get("/api/v1/annotation-projects/capabilities").json()[
        "manage_position_costs"
    ]
    actor = User.objects.get(pk=admin_client.session["_auth_user_id"])
    User.objects.filter(pk=actor.pk).update(is_superuser=False)
    assert not can_manage_position_costs(actor)
    assert not admin_client.get("/api/v1/annotation-projects/capabilities").json()[
        "manage_position_costs"
    ]
    assert admin_client.get(URL).status_code == 403


def test_exact_position_history_does_not_include_similar_names(admin_client):
    for name in ("项目经理", "中级项目经理"):
        admin_client.post(
            URL + "/versions",
            data={"position_name": name, "effective_month": "2026-07", "daily_cost": "1"},
            content_type="application/json",
        )
    result = admin_client.get(URL, {"mode": "history", "position_name": "项目经理"}).json()
    assert result["total"] == 1
    assert [row["position_name"] for row in result["items"]] == ["项目经理"]
