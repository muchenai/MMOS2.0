from urllib.parse import quote

import httpx
from django.views.decorators.debug import sensitive_variables

from modules.integration.feishu.oauth_client import (
    CONTACT_URL,
    TENANT_TOKEN_URL,
    FeishuError,
    identifier,
    object_field,
)

from .apps import login_app

SCOPES_URL = "https://open.feishu.cn/open-apis/contact/v3/scopes"
DEPARTMENTS_URL = "https://open.feishu.cn/open-apis/contact/v3/departments/"
FIND_USERS_URL = "https://open.feishu.cn/open-apis/contact/v3/users/find_by_department"
BATCH_USERS_URL = "https://open.feishu.cn/open-apis/contact/v3/users/batch"
GROUPS_URL = "https://open.feishu.cn/open-apis/contact/v3/group/"
_INACTIVE_FLAGS = ("is_exited", "is_resigned", "is_frozen", "is_unjoin")


def _id_list(values):
    if not isinstance(values, list) or not all(
        isinstance(item, str) and item.strip() for item in values
    ):
        raise FeishuError("upstream_invalid")
    return [item.strip() for item in values]


def _unique(values):
    result, seen = [], set()
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _directory_user(item):
    if not isinstance(item, dict):
        raise FeishuError("upstream_invalid")
    open_id = identifier(item, "open_id")
    status = item.get("status")
    name = item.get("name", "")
    employee_no = item.get("employee_no", "")
    if (
        not isinstance(status, dict)
        or not isinstance(name, str)
        or not isinstance(employee_no, str)
    ):
        raise FeishuError("identity_incomplete")
    name = name.strip()
    employee_no = employee_no.strip()
    if len(name) > 128 or len(employee_no) > 64:
        raise FeishuError("identity_incomplete")
    active = status.get("is_activated") is True and all(
        status.get(flag) is False for flag in _INACTIVE_FLAGS
    )
    identity = {
        "open_id": open_id,
        "name": name,
        "employee_no": employee_no,
        "status": "ACTIVE" if active else "INACTIVE",
    }
    for field in ("user_id", "union_id"):
        if field in item:
            identity[field] = identifier(item, field, required=False)
    return identity


def detect_user_id_type(user_id: str) -> str:
    if user_id.startswith("ou_"):
        return "open_id"
    if user_id.startswith("on_"):
        return "union_id"
    return "user_id"


class FeishuContactClient:
    def __init__(self, transport=None, *, app=None):
        self.transport = transport
        self.app = app or login_app()

    @sensitive_variables()
    def fetch_employment_states(self, open_ids):
        from .employment_contact import fetch_employment_states

        return fetch_employment_states(self, open_ids)

    @sensitive_variables()
    def _json(self, client, method, url, **kwargs):
        try:
            response = client.request(method, url, **kwargs)
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError):
            raise FeishuError("feishu_unavailable") from None
        if not isinstance(body, dict) or body.get("code", 0) != 0 or body.get("error"):
            raise FeishuError("feishu_rejected")
        return body

    @sensitive_variables()
    def _fetch_contact_raw(
        self, user_id: str, user_id_type: str | None = None, *, timeout: float = 10
    ) -> dict:
        if not isinstance(user_id, str) or not user_id.strip():
            raise FeishuError("identity_incomplete")
        user_id = user_id.strip()
        user_id_type = user_id_type or detect_user_id_type(user_id)
        with httpx.Client(
            timeout=timeout, follow_redirects=False, transport=self.transport
        ) as client:
            token = self._json(
                client,
                "POST",
                TENANT_TOKEN_URL,
                json={
                    "app_id": self.app.app_id,
                    "app_secret": self.app.app_secret,
                },
            )
            headers = {"Authorization": f"Bearer {identifier(token, 'tenant_access_token', 4096)}"}
            contact = object_field(
                object_field(
                    self._json(
                        client,
                        "GET",
                        CONTACT_URL + quote(user_id, safe=""),
                        headers=headers,
                        params={"user_id_type": user_id_type},
                    ),
                    "data",
                ),
                "user",
            )
            if identifier(contact, user_id_type) != user_id:
                raise FeishuError("identity_conflict")
            return contact

    @sensitive_variables()
    def fetch_contact(self, user_id: str, user_id_type: str | None = None) -> dict:
        contact = self._fetch_contact_raw(user_id, user_id_type)
        return {
            "user_id": identifier(contact, "user_id", required=False),
            "open_id": identifier(contact, "open_id", required=False),
            "union_id": identifier(contact, "union_id", required=False),
            "employee_no": identifier(contact, "employee_no", 64, required=False),
        }

    @sensitive_variables()
    def fetch_contact_reference(self, user_id: str, user_id_type: str | None = None) -> dict:
        """读取联系人稳定标识与仅展示用的飞书姓名/工号参考信息；绝不用于自动绑定主库。"""
        contact = self._fetch_contact_raw(user_id, user_id_type, timeout=5)
        raw_name = contact.get("name")
        name = raw_name.strip()[:128] if isinstance(raw_name, str) else ""
        return {
            "user_id": identifier(contact, "user_id", required=False),
            "open_id": identifier(contact, "open_id", required=False),
            "union_id": identifier(contact, "union_id", required=False),
            "employee_no": identifier(contact, "employee_no", 64, required=False),
            "name": name,
        }

    def _paged_items(self, client, headers, url, params, *, items_key="items"):
        page_token, seen = "", set()
        while True:
            query = {**params, "page_size": 50}
            if page_token:
                query["page_token"] = page_token
            data = self._json(client, "GET", url, headers=headers, params=query).get("data")
            if not isinstance(data, dict):
                raise FeishuError("upstream_invalid")
            # 空的末页可能只返回 has_more=false；显式 null 或缺失续页数据不接受。
            items = data.get(items_key, [] if data.get("has_more") is False else None)
            if not isinstance(items, list) or type(data.get("has_more")) is not bool:
                raise FeishuError("snapshot_incomplete")
            yield items
            if data.get("has_more") is not True:
                return
            page_token = data.get("page_token")
            if not isinstance(page_token, str) or not page_token or page_token in seen:
                raise FeishuError("snapshot_incomplete")
            seen.add(page_token)

    @sensitive_variables()
    def fetch_contacts_by_user_ids(self, user_ids):
        """只读取明确的稳定 ID，严格校验完整覆盖；不按姓名或缺失结果猜测。"""
        user_ids = _id_list(user_ids)
        if len(user_ids) != len(set(user_ids)) or any(
            value.startswith(("ou_", "on_")) for value in user_ids
        ):
            raise FeishuError("identity_conflict")
        if not user_ids:
            return {}
        with httpx.Client(timeout=10, follow_redirects=False, transport=self.transport) as client:
            token = self._json(
                client,
                "POST",
                TENANT_TOKEN_URL,
                json={
                    "app_id": self.app.app_id,
                    "app_secret": self.app.app_secret,
                },
            )
            headers = {"Authorization": f"Bearer {identifier(token, 'tenant_access_token', 4096)}"}
            results = {}
            for offset in range(0, len(user_ids), 50):
                requested = user_ids[offset : offset + 50]
                body = self._json(
                    client,
                    "GET",
                    BATCH_USERS_URL,
                    headers=headers,
                    params={"user_id_type": "user_id", "user_ids": requested},
                )
                data = object_field(body, "data")
                items = data.get("items")
                if not isinstance(items, list):
                    raise FeishuError("snapshot_incomplete")
                received = [identifier(item, "user_id") for item in items]
                if len(received) != len(set(received)) or set(received) != set(requested):
                    raise FeishuError("snapshot_incomplete")
                for item in items:
                    key = identifier(item, "user_id")
                    results[key] = {
                        "user_id": key,
                        "open_id": identifier(item, "open_id"),
                        "employee_no": identifier(item, "employee_no", 64),
                        "union_id": identifier(item, "union_id", required=False),
                    }
            return results

    def _scope_ids(self, client, headers):
        departments, users, groups = [], [], []
        page_token, seen = "", set()
        while True:
            params = {
                "department_id_type": "department_id",
                "user_id_type": "open_id",
                "page_size": 100,
            }
            if page_token:
                params["page_token"] = page_token
            data = self._json(client, "GET", SCOPES_URL, headers=headers, params=params).get("data")
            if not isinstance(data, dict):
                raise FeishuError("upstream_invalid")
            if type(data.get("has_more")) is not bool or not any(
                key in data for key in ("department_ids", "user_ids", "group_ids")
            ):
                raise FeishuError("snapshot_incomplete")
            # 飞书会省略空列表；显式 null/错误类型仍拒绝，不跳过分页或组成员。
            departments.extend(_id_list(data.get("department_ids", [])))
            users.extend(_id_list(data.get("user_ids", [])))
            groups.extend(_id_list(data.get("group_ids", [])))
            if data.get("has_more") is not True:
                for group_id in _unique(groups):
                    for kind, id_type, targets in (
                        ("user", "open_id", users),
                        ("department", "department_id", departments),
                    ):
                        for members in self._paged_items(
                            client,
                            headers,
                            GROUPS_URL + quote(group_id, safe="") + "/member/simplelist",
                            {"member_type": kind, "member_id_type": id_type},
                            items_key="memberlist",
                        ):
                            for member in members:
                                if (
                                    not isinstance(member, dict)
                                    or member.get("member_type") != kind
                                ):
                                    raise FeishuError("upstream_invalid")
                                targets.append(identifier(member, "member_id"))
                return _unique(departments), _unique(users)
            page_token = data.get("page_token")
            if not isinstance(page_token, str) or not page_token or page_token in seen:
                raise FeishuError("snapshot_incomplete")
            seen.add(page_token)

    def _merge_users(self, merged, items):
        for item in items:
            user = _directory_user(item)
            previous = merged.get(user["open_id"])
            if previous is not None and previous != user:
                raise FeishuError("identity_conflict")
            merged[user["open_id"]] = user

    @sensitive_variables()
    def _directory_users_with_scope(self):
        """读取应用可见部门树和单独授权用户。分页不完整时不返回部分结果。"""
        with httpx.Client(timeout=20, follow_redirects=False, transport=self.transport) as client:
            token = self._json(
                client,
                "POST",
                TENANT_TOKEN_URL,
                json={
                    "app_id": self.app.app_id,
                    "app_secret": self.app.app_secret,
                },
            )
            headers = {"Authorization": f"Bearer {identifier(token, 'tenant_access_token', 4096)}"}
            department_ids, user_ids = self._scope_ids(client, headers)
            child_ids = []
            for department_id in department_ids:
                for items in self._paged_items(
                    client,
                    headers,
                    DEPARTMENTS_URL + quote(department_id, safe="") + "/children",
                    {
                        "department_id_type": "department_id",
                        "user_id_type": "open_id",
                        "fetch_child": "true",
                    },
                ):
                    for item in items:
                        if not isinstance(item, dict):
                            raise FeishuError("upstream_invalid")
                        child_ids.append(identifier(item, "open_department_id"))
            queries = [("department_id", "0")]
            queries.extend(("department_id", department_id) for department_id in department_ids)
            queries.extend(
                ("open_department_id", department_id) for department_id in _unique(child_ids)
            )
            merged = {}
            for department_id_type, department_id in _unique(queries):
                for items in self._paged_items(
                    client,
                    headers,
                    FIND_USERS_URL,
                    {
                        "department_id": department_id,
                        "department_id_type": department_id_type,
                        "user_id_type": "open_id",
                    },
                ):
                    self._merge_users(merged, items)
            for offset in range(0, len(user_ids), 50):
                data = self._json(
                    client,
                    "GET",
                    BATCH_USERS_URL,
                    headers=headers,
                    params={"user_id_type": "open_id", "user_ids": user_ids[offset : offset + 50]},
                ).get("data")
                if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                    raise FeishuError("upstream_invalid")
                received = [identifier(item, "open_id") for item in data["items"]]
                if len(received) != len(set(received)) or set(received) != set(
                    user_ids[offset : offset + 50]
                ):
                    raise FeishuError("snapshot_incomplete")
                self._merge_users(merged, data["items"])
            return [merged[key] for key in sorted(merged)], department_ids, user_ids

    @sensitive_variables()
    def list_directory_users(self) -> list[dict]:
        users, _, _ = self._directory_users_with_scope()
        return users

    @sensitive_variables()
    def organization_snapshot(self) -> dict:
        """Read a complete app-visible snapshot using open department IDs consistently."""
        visible_users, initial_departments, initial_users = self._directory_users_with_scope()
        visible_by_id = {row["open_id"]: row for row in visible_users}
        with httpx.Client(timeout=20, follow_redirects=False, transport=self.transport) as client:
            token = self._json(
                client,
                "POST",
                TENANT_TOKEN_URL,
                json={
                    "app_id": self.app.app_id,
                    "app_secret": self.app.app_secret,
                },
            )
            headers = {"Authorization": f"Bearer {identifier(token, 'tenant_access_token', 4096)}"}
            scope_departments, scope_users = self._scope_ids(client, headers)
            if set(initial_departments) != set(scope_departments) or set(initial_users) != set(
                scope_users
            ):
                raise FeishuError("snapshot_incomplete")
            visible_department_ids = set()
            for scope_id in scope_departments:
                if scope_id != "0":
                    data = self._json(
                        client,
                        "GET",
                        DEPARTMENTS_URL + quote(scope_id, safe=""),
                        headers=headers,
                        params={"department_id_type": "department_id"},
                    ).get("data")
                    department = data.get("department") if isinstance(data, dict) else None
                    if not isinstance(department, dict):
                        raise FeishuError("snapshot_incomplete")
                    visible_department_ids.add(identifier(department, "open_department_id"))
                for page in self._paged_items(
                    client,
                    headers,
                    DEPARTMENTS_URL + quote(scope_id, safe="") + "/children",
                    {"department_id_type": "department_id", "fetch_child": "true"},
                ):
                    for child in page:
                        if not isinstance(child, dict):
                            raise FeishuError("upstream_invalid")
                        visible_department_ids.add(identifier(child, "open_department_id"))
            users = []
            for offset in range(0, len(visible_users), 50):
                open_ids = [row["open_id"] for row in visible_users[offset : offset + 50]]
                data = self._json(
                    client,
                    "GET",
                    BATCH_USERS_URL,
                    headers=headers,
                    params={
                        "user_id_type": "open_id",
                        "department_id_type": "open_department_id",
                        "user_ids": open_ids,
                    },
                ).get("data")
                if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                    raise FeishuError("snapshot_incomplete")
                for item in data["items"]:
                    identity = _directory_user(item)
                    previous = visible_by_id.get(identity["open_id"])
                    if previous is None or previous != identity:
                        raise FeishuError("identity_conflict")
                    department_ids = _id_list(item.get("department_ids", []))
                    title = item.get("job_title", "")
                    if not isinstance(title, str) or len(title) > 128:
                        raise FeishuError("upstream_invalid")
                    users.append(
                        {
                            **identity,
                            "department_ids": _unique(department_ids),
                            "job_title": title.strip(),
                        }
                    )
            by_id = {row["open_id"]: row for row in users}
            if (
                len(users) != len(visible_users)
                or len(by_id) != len(visible_users)
                or set(by_id) != {row["open_id"] for row in visible_users}
            ):
                raise FeishuError("snapshot_incomplete")
            departments = {}
            pending = visible_department_ids | {
                department_id for user in users for department_id in user["department_ids"]
            }
            while pending:
                department_id = pending.pop()
                if department_id in departments or department_id == "0":
                    continue
                data = self._json(
                    client,
                    "GET",
                    DEPARTMENTS_URL + quote(department_id, safe=""),
                    headers=headers,
                    params={"department_id_type": "open_department_id"},
                ).get("data")
                department = data.get("department") if isinstance(data, dict) else None
                if not isinstance(department, dict):
                    raise FeishuError("snapshot_incomplete")
                external_id = identifier(department, "open_department_id")
                name = department.get("name")
                parent_id = department.get("parent_department_id")
                if (
                    external_id != department_id
                    or not isinstance(name, str)
                    or not name.strip()
                    or (not isinstance(parent_id, str) or not parent_id.strip())
                ):
                    raise FeishuError("upstream_invalid")
                departments[external_id] = {
                    "external_id": external_id,
                    "name": name.strip(),
                    "parent_external_id": parent_id,
                }
                if parent_id != "0" and parent_id not in departments:
                    pending.add(parent_id)
            return {
                "scope": {
                    "department_ids": scope_departments,
                    "user_ids": scope_users,
                    "complete": True,
                },
                "departments": [departments[key] for key in sorted(departments)],
                "users": [by_id[key] for key in sorted(by_id)],
            }
