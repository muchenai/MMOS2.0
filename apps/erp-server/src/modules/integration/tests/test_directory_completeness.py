"""不完整分页或显式授权漏回必须拒绝整个快照，不能降级为部分成功。"""

import httpx
import pytest

from modules.integration.feishu.contact_client import FeishuContactClient
from modules.integration.feishu.oauth_client import FeishuError


def directory_client(scope, pages, batch=None, group_pages=None):
    def handler(request):
        path = request.url.path
        if path.endswith("tenant_access_token/internal"):
            data = {"code": 0, "tenant_access_token": "test-only"}
        elif path.endswith("/scopes"):
            data = {"code": 0, "data": scope}
        elif path.endswith("/users/batch"):
            data = {"code": 0, "data": {"items": batch or []}}
        elif path.endswith("/member/simplelist"):
            assert group_pages is not None, "用户组授权必须显式模拟成员读取"
            data = {"code": 0, "data": group_pages.pop(0)}
        else:
            data = {"code": 0, "data": pages.pop(0)}
        return httpx.Response(200, json=data)

    return FeishuContactClient(httpx.MockTransport(handler))


@pytest.mark.parametrize("missing", ["has_more"])
def test_scope_final_page_requires_completeness_fields(settings, missing):
    scope = {"department_ids": [], "user_ids": [], "has_more": False}
    del scope[missing]
    with pytest.raises(FeishuError, match="snapshot_incomplete"):
        directory_client(scope, [{"items": [], "has_more": False}]).list_directory_users()


@pytest.mark.parametrize("missing", ["department_ids", "user_ids"])
def test_scope_optional_empty_collection_can_be_omitted(settings, missing):
    scope = {"department_ids": [], "user_ids": [], "has_more": False}
    del scope[missing]
    assert directory_client(scope, [{"has_more": False}]).list_directory_users() == []


def test_scope_without_any_authorization_collection_is_incomplete(settings):
    with pytest.raises(FeishuError, match="snapshot_incomplete"):
        directory_client({"has_more": False}, []).list_directory_users()


@pytest.mark.parametrize(
    "page",
    [
        {"items": []},
        {"items": [], "has_more": 0},
        {"items": None, "has_more": False},
        {"has_more": True, "page_token": "next"},
    ],
)
def test_user_final_page_cannot_treat_missing_or_nonboolean_fields_as_complete(settings, page):
    with pytest.raises(FeishuError, match="snapshot_incomplete"):
        directory_client(
            {"department_ids": [], "user_ids": [], "has_more": False}, [page]
        ).list_directory_users()


def test_user_terminal_empty_page_can_omit_items(settings):
    assert (
        directory_client(
            {"department_ids": [], "user_ids": [], "has_more": False},
            [{"has_more": False}],
        ).list_directory_users()
        == []
    )


def test_explicit_authorized_user_missing_fails_instead_of_partial_success(settings):
    with pytest.raises(FeishuError, match="snapshot_incomplete"):
        directory_client(
            {"department_ids": [], "user_ids": ["ou_missing"], "has_more": False},
            [{"items": [], "has_more": False}],
        ).list_directory_users()


def test_repeated_page_token_rejects_partial_users(settings):
    with pytest.raises(FeishuError, match="snapshot_incomplete"):
        directory_client(
            {"department_ids": [], "user_ids": [], "has_more": False},
            [
                {"items": [], "has_more": True, "page_token": "loop"},
                {"items": [], "has_more": True, "page_token": "loop"},
            ],
        ).list_directory_users()


def user(user_id="u-1"):
    return {
        "open_id": "ou_one",
        "user_id": user_id,
        "union_id": "on_one",
        "employee_no": "E-1",
        "name": "员工",
        "department_ids": [],
        "job_title": "",
        "status": {
            "is_activated": True,
            "is_exited": False,
            "is_resigned": False,
            "is_frozen": False,
            "is_unjoin": False,
        },
    }


def test_identity_change_between_department_pages_is_not_silently_discarded(settings):
    with pytest.raises(FeishuError, match="identity_conflict"):
        directory_client(
            {"department_ids": ["D1"], "user_ids": [], "has_more": False},
            [
                {"items": [], "has_more": False},
                {"items": [user()], "has_more": False},
                {"items": [user("u-different")], "has_more": False},
            ],
        ).list_directory_users()


def test_changed_authorization_scope_between_snapshot_passes_is_incomplete(settings):
    scopes = []

    def handler(request):
        path = request.url.path
        if path.endswith("tenant_access_token/internal"):
            body = {"code": 0, "tenant_access_token": "test-only"}
        elif path.endswith("/scopes"):
            scopes.append(path)
            body = {
                "code": 0,
                "data": {
                    "department_ids": [],
                    "user_ids": ["ou_one" if len(scopes) == 1 else "ou_missing"],
                    "has_more": False,
                },
            }
        elif path.endswith("/users/batch"):
            body = {"code": 0, "data": {"items": [user()]}}
        else:
            body = {"code": 0, "data": {"items": [], "has_more": False}}
        return httpx.Response(200, json=body)

    with pytest.raises(FeishuError, match="snapshot_incomplete"):
        FeishuContactClient(httpx.MockTransport(handler)).organization_snapshot()


def test_unexpanded_group_authorization_cannot_be_reported_as_complete(settings):
    with pytest.raises(FeishuError, match="snapshot_incomplete"):
        directory_client(
            {"department_ids": [], "user_ids": [], "group_ids": ["g1"], "has_more": False},
            [{"items": [], "has_more": False}],
            group_pages=[{"memberlist": [], "has_more": True}],
        ).list_directory_users()
