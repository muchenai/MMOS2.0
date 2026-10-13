"""飞书授权用户组必须完整展开；HTTP 是边界，分页/类型/去重由真实适配器验证。"""

import httpx
import pytest

from modules.integration.feishu.contact_client import FeishuContactClient
from modules.integration.feishu.oauth_client import FeishuError


def read_scope(handler):
    adapter = FeishuContactClient(transport=httpx.MockTransport(handler))
    with httpx.Client(transport=adapter.transport) as client:
        return adapter._scope_ids(client, {"Authorization": "Bearer unit-test"})


def test_terminal_empty_page_accepts_feishu_omitted_list_but_not_incomplete_pagination():
    adapter = FeishuContactClient()
    for body, allowed in (({"has_more": False}, True), ({"has_more": True}, False)):

        def handler(request, body=body):
            return httpx.Response(200, json={"code": 0, "data": body})

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            pages = adapter._paged_items(client, {}, "https://open.feishu.cn/children", {})
            if allowed:
                assert list(pages) == [[]]
            else:
                with pytest.raises(FeishuError):
                    list(pages)


def test_scope_expands_users_and_departments_in_groups_and_handles_omitted_empty_lists():
    calls = []

    def handler(request):
        calls.append((request.url.path, dict(request.url.params)))
        if request.url.path.endswith("/scopes"):
            data = {"department_ids": ["D1"], "group_ids": ["g1", "g2"], "has_more": False}
        else:
            kind = request.url.params["member_type"]
            assert request.url.params["member_id_type"] == (
                "open_id" if kind == "user" else "department_id"
            )
            data = {
                "memberlist": [
                    {"member_id": "ou_member" if kind == "user" else "D2", "member_type": kind}
                ],
                "has_more": False,
            }
        return httpx.Response(200, json={"code": 0, "data": data})

    assert read_scope(handler) == (["D1", "D2"], ["ou_member"])
    assert len(calls) == 5


def test_group_membership_pagination_is_complete():
    def handler(request):
        if request.url.path.endswith("/scopes"):
            data = {
                "department_ids": [],
                "user_ids": ["ou_direct"],
                "group_ids": ["g1"],
                "has_more": False,
            }
        elif request.url.params["member_type"] == "department":
            data = {"memberlist": [], "has_more": False}
        elif request.url.params.get("page_token"):
            data = {
                "memberlist": [{"member_id": "ou_second", "member_type": "user"}],
                "has_more": False,
            }
        else:
            data = {
                "memberlist": [{"member_id": "ou_first", "member_type": "user"}],
                "has_more": True,
                "page_token": "next",
            }
        return httpx.Response(200, json={"code": 0, "data": data})

    assert read_scope(handler) == ([], ["ou_direct", "ou_first", "ou_second"])


@pytest.mark.parametrize(
    "bad_data",
    [
        {"memberlist": [], "has_more": True},
        {"memberlist": [{"member_id": "D2", "member_type": "department"}], "has_more": False},
        {"memberlist": None, "has_more": False},
    ],
)
def test_incomplete_or_wrong_member_type_never_yields_partial_scope(bad_data):
    def handler(request):
        data = (
            {"department_ids": [], "user_ids": [], "group_ids": ["g1"], "has_more": False}
            if request.url.path.endswith("/scopes")
            else bad_data
        )
        return httpx.Response(200, json={"code": 0, "data": data})

    with pytest.raises(FeishuError):
        read_scope(handler)


def test_missing_group_read_permission_remains_failure():
    def handler(request):
        if request.url.path.endswith("/scopes"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "department_ids": [],
                        "user_ids": [],
                        "group_ids": ["g1"],
                        "has_more": False,
                    },
                },
            )
        return httpx.Response(403, json={"code": 99991672, "msg": "scope missing"})

    with pytest.raises(FeishuError):
        read_scope(handler)
