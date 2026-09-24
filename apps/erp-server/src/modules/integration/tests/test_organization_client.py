import json
from importlib import import_module

import httpx
import pytest

from modules.integration.feishu.oauth_client import FeishuError


def _page(items, *, has_more=False, page_token=""):
    data = {"items": items, "has_more": has_more}
    if page_token:
        data["page_token"] = page_token
    return {"code": 0, "data": data}


def _user():
    return {
        "open_id": "ou-1",
        "employee_no": "E-1",
        "name": "张三",
        "department_ids": ["od-1", "od-2"],
        "orders": [
            {"department_id": "od-1", "department_order": 100},
            {"department_id": "od-2", "department_order": 50},
        ],
        "job_title": "招聘专员",
        "status": {
            "is_activated": True,
            "is_exited": False,
            "is_resigned": False,
            "is_frozen": False,
            "is_unjoin": False,
        },
    }


def _transport(routes, seen):
    def handle(request):
        seen.append(request)
        key = (request.method, request.url.path)
        body = routes[key]
        return httpx.Response(200, json=body)

    return httpx.MockTransport(handle)


def _routes():
    return {
        ("POST", "/open-apis/auth/v3/tenant_access_token/internal"): {
            "code": 0,
            "tenant_access_token": "test-token",
        },
        ("GET", "/open-apis/contact/v3/scopes"): {
            "code": 0,
            "data": {"department_ids": ["D1"], "user_ids": [], "has_more": False},
        },
        ("GET", "/open-apis/contact/v3/departments/D1"): {
            "code": 0,
            "data": {
                "department": {
                    "department_id": "D1",
                    "open_department_id": "od-1",
                    "parent_department_id": "0",
                    "name": "人事处",
                    "status": {"is_deleted": False},
                }
            },
        },
        ("GET", "/open-apis/contact/v3/departments/od-1/children"): _page(
            [
                {
                    "department_id": "D2",
                    "open_department_id": "od-2",
                    "parent_department_id": "od-1",
                    "name": "招聘组",
                    "status": {"is_deleted": False},
                }
            ]
        ),
        ("GET", "/open-apis/contact/v3/departments/od-2/children"): _page([]),
        ("GET", "/open-apis/contact/v3/job_titles"): _page(
            [{"job_title_id": "jt-1", "name": "招聘专员", "status": True}]
        ),
        ("GET", "/open-apis/contact/v3/users/find_by_department"): _page([_user()]),
    }


def test_fetch_snapshot_contains_department_tree_titles_and_user_assignment(settings):
    settings.FEISHU_CLIENT_ID = "org-test"
    settings.FEISHU_CLIENT_SECRET = "test-secret"
    seen = []
    module = import_module("modules.integration.feishu.organization_client")
    client = module.FeishuOrganizationClient(transport=_transport(_routes(), seen))

    snapshot = client.fetch_snapshot()

    assert [
        (row["open_department_id"], row["parent_department_id"]) for row in snapshot.departments
    ] == [
        ("od-1", "0"),
        ("od-2", "od-1"),
    ]
    assert snapshot.job_titles == ({"job_title_id": "jt-1", "name": "招聘专员", "status": True},)
    assert snapshot.users[0]["department_ids"] == ["od-1", "od-2"]
    assert snapshot.users[0]["job_title"] == "招聘专员"
    assert len(snapshot.snapshot_hash) == 64
    assert any(
        request.url.params.get("department_id_type") == "open_department_id" for request in seen
    )


def test_repeated_page_token_rejects_snapshot(settings):
    settings.FEISHU_CLIENT_ID = "org-test"
    settings.FEISHU_CLIENT_SECRET = "test-secret"
    routes = _routes()
    routes[("GET", "/open-apis/contact/v3/job_titles")] = _page(
        [], has_more=True, page_token="same"
    )
    module = import_module("modules.integration.feishu.organization_client")
    client = module.FeishuOrganizationClient(transport=_transport(routes, []))

    with pytest.raises(FeishuError, match="snapshot_incomplete"):
        client.fetch_snapshot()


@pytest.mark.parametrize(
    "malformed",
    [
        {"has_more": False},
        {"items": [], "has_more": "false"},
        {"items": []},
    ],
)
def test_missing_pagination_contract_rejects_snapshot(settings, malformed):
    settings.FEISHU_CLIENT_ID = "org-test"
    settings.FEISHU_CLIENT_SECRET = "test-secret"
    routes = _routes()
    routes[("GET", "/open-apis/contact/v3/job_titles")] = {"code": 0, "data": malformed}
    module = import_module("modules.integration.feishu.organization_client")
    client = module.FeishuOrganizationClient(transport=_transport(routes, []))

    with pytest.raises(FeishuError, match="snapshot_incomplete"):
        client.fetch_snapshot()


@pytest.mark.parametrize("missing_field", ["employee_no", "job_title"])
def test_missing_required_user_field_rejects_snapshot(settings, missing_field):
    settings.FEISHU_CLIENT_ID = "org-test"
    settings.FEISHU_CLIENT_SECRET = "test-secret"
    routes = _routes()
    user = _user()
    user.pop(missing_field)
    routes[("GET", "/open-apis/contact/v3/users/find_by_department")] = _page([user])
    module = import_module("modules.integration.feishu.organization_client")
    client = module.FeishuOrganizationClient(transport=_transport(routes, []))

    with pytest.raises(FeishuError, match="snapshot_incomplete"):
        client.fetch_snapshot()


def test_missing_directly_scoped_user_rejects_snapshot(settings):
    settings.FEISHU_CLIENT_ID = "org-test"
    settings.FEISHU_CLIENT_SECRET = "test-secret"
    routes = _routes()
    routes[("GET", "/open-apis/contact/v3/scopes")] = {
        "code": 0,
        "data": {"department_ids": ["D1"], "user_ids": ["ou-missing"], "has_more": False},
    }
    routes[("GET", "/open-apis/contact/v3/users/batch")] = {"code": 0, "data": {"items": []}}
    module = import_module("modules.integration.feishu.organization_client")
    client = module.FeishuOrganizationClient(transport=_transport(routes, []))

    with pytest.raises(FeishuError, match="snapshot_incomplete"):
        client.fetch_snapshot()


def test_patch_user_only_sends_managed_fields(settings):
    settings.FEISHU_CLIENT_ID = "org-test"
    settings.FEISHU_CLIENT_SECRET = "test-secret"
    seen = []
    routes = {
        ("POST", "/open-apis/auth/v3/tenant_access_token/internal"): {
            "code": 0,
            "tenant_access_token": "test-token",
        },
        ("PATCH", "/open-apis/contact/v3/users/ou-1"): {
            "code": 0,
            "data": {"user": _user()},
        },
    }
    module = import_module("modules.integration.feishu.organization_client")
    client = module.FeishuOrganizationClient(transport=_transport(routes, seen))

    result = client.patch_user("ou-1", {"job_title": "招聘专员"})

    assert result["open_id"] == "ou-1"
    assert seen[1].url.params["user_id_type"] == "open_id"
    assert seen[1].url.params["department_id_type"] == "open_department_id"
    assert json.loads(seen[1].content) == {"job_title": "招聘专员"}


def test_create_department_returns_stable_external_id(settings):
    settings.FEISHU_CLIENT_ID = "org-test"
    settings.FEISHU_CLIENT_SECRET = "test-secret"
    seen = []
    routes = {
        ("POST", "/open-apis/auth/v3/tenant_access_token/internal"): {
            "code": 0,
            "tenant_access_token": "test-token",
        },
        ("POST", "/open-apis/contact/v3/departments"): {
            "code": 0,
            "data": {
                "department": {
                    "department_id": "D3",
                    "open_department_id": "od-3",
                    "parent_department_id": "0",
                    "name": "行政处",
                    "status": {"is_deleted": False},
                }
            },
        },
    }
    module = import_module("modules.integration.feishu.organization_client")
    client = module.FeishuOrganizationClient(transport=_transport(routes, seen))

    result = client.create_department(
        {"name": "行政处", "parent_department_id": "0", "department_id": "erp-123"}
    )

    assert result["open_department_id"] == "od-3"
    assert json.loads(seen[1].content) == {
        "name": "行政处",
        "parent_department_id": "0",
        "department_id": "erp-123",
    }


def test_custom_department_lookup_does_not_treat_permission_error_as_absence(settings):
    settings.FEISHU_CLIENT_ID = "org-test"
    settings.FEISHU_CLIENT_SECRET = "test-secret"

    def handle(request):
        if request.url.path.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "test-token"})
        return httpx.Response(200, json={"code": 99991672, "msg": "permission denied"})

    module = import_module("modules.integration.feishu.organization_client")
    client = module.FeishuOrganizationClient(transport=httpx.MockTransport(handle))

    with pytest.raises(FeishuError):
        client.get_department_by_custom_id("erp-test")


def test_custom_department_lookup_reuses_one_validated_snapshot(settings):
    settings.FEISHU_CLIENT_ID = "org-test"
    settings.FEISHU_CLIENT_SECRET = "test-secret"
    seen = []
    module = import_module("modules.integration.feishu.organization_client")
    client = module.FeishuOrganizationClient(transport=_transport(_routes(), seen))

    assert client.get_department_by_custom_id("unknown-1") is None
    assert client.get_department_by_custom_id("unknown-2") is None
    assert sum(request.url.path == "/open-apis/contact/v3/scopes" for request in seen) == 1


def test_list_job_titles_uses_complete_pages(settings):
    settings.FEISHU_CLIENT_ID = "org-test"
    settings.FEISHU_CLIENT_SECRET = "test-secret"
    routes = _routes()
    module = import_module("modules.integration.feishu.organization_client")
    client = module.FeishuOrganizationClient(transport=_transport(routes, []))

    assert client.list_job_titles() == [
        {"job_title_id": "jt-1", "name": "招聘专员", "status": True}
    ]
