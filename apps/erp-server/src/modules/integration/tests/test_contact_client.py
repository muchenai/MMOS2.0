import httpx
import pytest

from modules.integration.feishu.contact_client import (
    FeishuContactClient,
    detect_user_id_type,
)
from modules.integration.feishu.oauth_client import FeishuError


@pytest.fixture
def settings_app(settings):
    settings.FEISHU_CLIENT_ID = "cli-test"
    settings.FEISHU_CLIENT_SECRET = "unit-test-secret"
    return settings


def transport_for(bodies, requests):
    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=bodies[len(requests) - 1])

    return httpx.MockTransport(handler)


def contact_body(*, user_id="u-1", open_id="ou_1", union_id="on_1", employee_no="E-001"):
    return {
        "code": 0,
        "data": {
            "user": {
                "user_id": user_id,
                "open_id": open_id,
                "union_id": union_id,
                "employee_no": employee_no,
            }
        },
    }


@pytest.mark.parametrize(
    ("user_id", "expected"),
    [("ou_abc", "open_id"), ("on_abc", "union_id"), ("u-abc", "user_id")],
)
def test_detect_user_id_type(user_id, expected):
    assert detect_user_id_type(user_id) == expected


def test_fetch_contact_uses_tenant_token_and_returns_identity_fields(settings_app):
    requests = []
    client = FeishuContactClient(
        transport_for(
            [{"code": 0, "tenant_access_token": "t-test"}, contact_body()],
            requests,
        )
    )
    contact = client.fetch_contact("ou_1")
    assert contact == {
        "user_id": "u-1",
        "open_id": "ou_1",
        "union_id": "on_1",
        "employee_no": "E-001",
    }
    assert requests[0].url.path.endswith("/auth/v3/tenant_access_token/internal")
    assert requests[1].url.params["user_id_type"] == "open_id"
    assert requests[1].headers["Authorization"] == "Bearer t-test"


def test_fetch_contact_reference_includes_display_name(settings_app):
    body = contact_body()
    body["data"]["user"]["name"] = "  张三  "
    client = FeishuContactClient(
        transport_for([{"code": 0, "tenant_access_token": "t-test"}, body], [])
    )
    ref = client.fetch_contact_reference("ou_1")
    assert ref == {
        "user_id": "u-1",
        "open_id": "ou_1",
        "union_id": "on_1",
        "employee_no": "E-001",
        "name": "张三",
    }


def test_fetch_contact_uses_union_id_type(settings_app):
    requests = []
    client = FeishuContactClient(
        transport_for(
            [{"code": 0, "tenant_access_token": "t-test"}, contact_body(union_id="on_2")],
            requests,
        )
    )
    client.fetch_contact("on_2")
    assert requests[1].url.params["user_id_type"] == "union_id"


def test_fetch_contact_uses_user_id_type(settings_app):
    requests = []
    client = FeishuContactClient(
        transport_for(
            [{"code": 0, "tenant_access_token": "t-test"}, contact_body(user_id="emp-9")],
            requests,
        )
    )
    client.fetch_contact("emp-9")
    assert requests[1].url.params["user_id_type"] == "user_id"


def test_identity_conflict_when_returned_id_does_not_match(settings_app):
    requests = []
    client = FeishuContactClient(
        transport_for(
            [{"code": 0, "tenant_access_token": "t-test"}, contact_body(open_id="ou_other")],
            requests,
        )
    )
    with pytest.raises(FeishuError, match="identity_conflict"):
        client.fetch_contact("ou_1")


def test_missing_employee_no_is_returned_empty(settings_app):
    body = contact_body()
    del body["data"]["user"]["employee_no"]
    client = FeishuContactClient(
        transport_for([{"code": 0, "tenant_access_token": "t-test"}, body], [])
    )
    assert client.fetch_contact("ou_1")["employee_no"] == ""


def _status(**overrides):
    status = {
        "is_activated": True,
        "is_exited": False,
        "is_resigned": False,
        "is_frozen": False,
        "is_unjoin": False,
    }
    status.update(overrides)
    return status


def _directory_page(users, *, has_more=False, page_token=""):
    data = {"has_more": has_more, "items": users}
    if page_token:
        data["page_token"] = page_token
    return {"code": 0, "data": data}


def _directory_user(open_id, employee_no, name="张三", **status):
    return {
        "open_id": open_id,
        "name": name,
        "employee_no": employee_no,
        "status": _status(**status),
    }


def test_list_directory_users_walks_scope_children_and_dedupes(settings_app):
    requests = []
    client = FeishuContactClient(
        transport_for(
            [
                {"code": 0, "tenant_access_token": "t-test"},
                {
                    "code": 0,
                    "data": {
                        "department_ids": ["D1"],
                        "user_ids": ["ou_root"],
                        "group_ids": [],
                        "has_more": False,
                    },
                },
                _directory_page([{"open_department_id": "od-1"}]),
                _directory_page([_directory_user("ou_root", "E-1", name="根用户")]),
                _directory_page([_directory_user("ou_dept", "E-2")]),
                _directory_page(
                    [
                        _directory_user("ou_dept", "E-2"),
                        _directory_user("ou_child", "", name="无工号"),
                    ]
                ),
                {
                    "code": 0,
                    "data": {"items": [_directory_user("ou_root", "E-1", name="根用户")]},
                },
            ],
            requests,
        )
    )

    assert client.list_directory_users() == [
        {"open_id": "ou_child", "name": "无工号", "employee_no": "", "status": "ACTIVE"},
        {"open_id": "ou_dept", "name": "张三", "employee_no": "E-2", "status": "ACTIVE"},
        {"open_id": "ou_root", "name": "根用户", "employee_no": "E-1", "status": "ACTIVE"},
    ]
    assert requests[2].url.path.endswith("/departments/D1/children")
    assert requests[3].url.params["department_id"] == "0"
    assert requests[3].url.params["department_id_type"] == "department_id"
    assert requests[5].url.params["department_id_type"] == "open_department_id"
    assert requests[6].url.params.get_list("user_ids") == ["ou_root"]


def test_list_directory_users_pages_until_complete(settings_app):
    requests = []
    client = FeishuContactClient(
        transport_for(
            [
                {"code": 0, "tenant_access_token": "t-test"},
                {
                    "code": 0,
                    "data": {
                        "department_ids": [],
                        "user_ids": [],
                        "has_more": True,
                        "page_token": "next",
                    },
                },
                {"code": 0, "data": {"department_ids": ["D2"], "user_ids": [], "has_more": False}},
                _directory_page([]),
                _directory_page(
                    [_directory_user("ou_1", "E-1")], has_more=True, page_token="users-2"
                ),
                _directory_page([_directory_user("ou_2", "E-2", is_unjoin=True)]),
                _directory_page([_directory_user("ou_3", "E-3")]),
            ],
            requests,
        )
    )

    listed = client.list_directory_users()
    assert [row["open_id"] for row in listed] == ["ou_1", "ou_2", "ou_3"]
    assert listed[1]["status"] == "INACTIVE"
    assert requests[2].url.params["page_token"] == "next"
    assert requests[5].url.params["page_token"] == "users-2"


def test_incomplete_directory_page_returns_nothing(settings_app):
    client = FeishuContactClient(
        transport_for(
            [
                {"code": 0, "tenant_access_token": "t-test"},
                {
                    "code": 0,
                    "data": {"department_ids": [], "user_ids": [], "has_more": True},
                },
            ],
            [],
        )
    )
    with pytest.raises(FeishuError, match="snapshot_incomplete"):
        client.list_directory_users()


def test_conflicting_directory_identity_fails_closed(settings_app):
    client = FeishuContactClient(
        transport_for(
            [
                {"code": 0, "tenant_access_token": "t-test"},
                {
                    "code": 0,
                    "data": {"department_ids": ["D1"], "user_ids": [], "has_more": False},
                },
                _directory_page([]),
                _directory_page([_directory_user("ou_1", "E-1")]),
                _directory_page([_directory_user("ou_1", "E-2")]),
            ],
            [],
        )
    )
    with pytest.raises(FeishuError, match="identity_conflict"):
        client.list_directory_users()


def test_network_errors_do_not_expose_credentials(settings_app):
    def handler(request):
        raise httpx.ConnectError("sensitive-upstream-content", request=request)

    with pytest.raises(FeishuError) as error:
        FeishuContactClient(httpx.MockTransport(handler)).fetch_contact("ou_1")
    assert str(error.value) == "feishu_unavailable"


def test_organization_snapshot_keeps_open_department_ids_and_job_titles(settings_app):
    requests = []

    def handler(request):
        requests.append(request)
        path = request.url.path
        if path.endswith("tenant_access_token/internal"):
            body = {"code": 0, "tenant_access_token": "t-test"}
        elif path.endswith("/scopes"):
            body = {
                "code": 0,
                "data": {"department_ids": ["D1"], "user_ids": [], "has_more": False},
            }
        elif path.endswith("/departments/D1/children"):
            body = _directory_page([{"open_department_id": "od-1"}])
        elif path.endswith("/users/find_by_department"):
            body = _directory_page([_directory_user("ou-1", "E-1")])
        elif path.endswith("/users/batch"):
            body = {
                "code": 0,
                "data": {
                    "items": [
                        {
                            **_directory_user("ou-1", "E-1"),
                            "department_ids": ["od-1"],
                            "job_title": "工程师",
                        }
                    ]
                },
            }
        elif path.endswith("/departments/D1") or path.endswith("/departments/od-1"):
            body = {
                "code": 0,
                "data": {
                    "department": {
                        "open_department_id": "od-1",
                        "name": "研发部",
                        "parent_department_id": "0",
                    }
                },
            }
        else:
            raise AssertionError(path)
        return httpx.Response(200, json=body)

    result = FeishuContactClient(httpx.MockTransport(handler)).organization_snapshot()
    assert result["scope"] == {"department_ids": ["D1"], "user_ids": [], "complete": True}
    assert result["departments"] == [
        {"external_id": "od-1", "name": "研发部", "parent_external_id": "0"}
    ]
    assert result["users"][0]["department_ids"] == ["od-1"]
    assert result["users"][0]["job_title"] == "工程师"
    assert any(r.url.path.endswith("/departments/od-1") for r in requests)


def test_organization_snapshot_includes_visible_empty_department(settings_app):
    def handler(request):
        path = request.url.path
        if path.endswith("tenant_access_token/internal"):
            body = {"code": 0, "tenant_access_token": "t-test"}
        elif path.endswith("/scopes"):
            body = {
                "code": 0,
                "data": {"department_ids": ["D1"], "user_ids": [], "has_more": False},
            }
        elif path.endswith("/departments/D1/children") or path.endswith(
            "/users/find_by_department"
        ):
            body = _directory_page([])
        elif path.endswith("/departments/D1") or path.endswith("/departments/od-1"):
            body = {
                "code": 0,
                "data": {
                    "department": {
                        "open_department_id": "od-1",
                        "name": "空部门",
                        "parent_department_id": "0",
                    }
                },
            }
        else:
            raise AssertionError(path)
        return httpx.Response(200, json=body)

    result = FeishuContactClient(httpx.MockTransport(handler)).organization_snapshot()
    assert result["users"] == []
    assert result["departments"] == [
        {"external_id": "od-1", "name": "空部门", "parent_external_id": "0"}
    ]
