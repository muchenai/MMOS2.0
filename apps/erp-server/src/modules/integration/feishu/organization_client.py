"""飞书通讯录组织快照与受管字段适配。"""

import hashlib
import json
from dataclasses import dataclass
from urllib.parse import quote

import httpx
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from .contact_client import (
    BATCH_USERS_URL,
    DEPARTMENTS_URL,
    FIND_USERS_URL,
    FeishuContactClient,
)
from .oauth_client import TENANT_TOKEN_URL, FeishuError, identifier, object_field

JOB_TITLES_URL = "https://open.feishu.cn/open-apis/contact/v3/job_titles"


@dataclass(frozen=True)
class DirectorySnapshot:
    departments: tuple[dict, ...]
    job_titles: tuple[dict, ...]
    users: tuple[dict, ...]
    scope: dict
    snapshot_hash: str


def _department(item: dict) -> dict:
    if not isinstance(item, dict):
        raise FeishuError("snapshot_incomplete")
    name = item.get("name")
    parent_id = item.get("parent_department_id")
    status = item.get("status")
    if (
        not isinstance(name, str)
        or not name.strip()
        or not isinstance(parent_id, str)
        or not parent_id
        or not isinstance(status, dict)
        or status.get("is_deleted") is not False
    ):
        raise FeishuError("snapshot_incomplete")
    return {
        "open_department_id": identifier(item, "open_department_id"),
        "department_id": identifier(item, "department_id", required=False),
        "parent_department_id": parent_id,
        "name": name.strip(),
    }


def _job_title(item: dict) -> dict:
    if not isinstance(item, dict) or not isinstance(item.get("name"), str):
        raise FeishuError("snapshot_incomplete")
    if not isinstance(item.get("status"), bool):
        raise FeishuError("snapshot_incomplete")
    return {
        "job_title_id": identifier(item, "job_title_id"),
        "name": item["name"].strip(),
        "status": item["status"],
    }


def _user(item: dict) -> dict:
    if not isinstance(item, dict):
        raise FeishuError("snapshot_incomplete")
    if "employee_no" not in item or "job_title" not in item:
        raise FeishuError("snapshot_incomplete")
    employee_no = item["employee_no"]
    name = item.get("name")
    department_ids = item.get("department_ids")
    orders = item.get("orders", [])
    job_title = item["job_title"]
    status = item.get("status")
    if (
        not isinstance(employee_no, str)
        or not isinstance(name, str)
        or not isinstance(department_ids, list)
        or not all(isinstance(value, str) and value for value in department_ids)
        or not isinstance(orders, list)
        or not isinstance(job_title, str)
        or not isinstance(status, dict)
    ):
        raise FeishuError("snapshot_incomplete")
    for order in orders:
        if (
            not isinstance(order, dict)
            or order.get("department_id") not in department_ids
            or not isinstance(order.get("department_order"), int)
        ):
            raise FeishuError("snapshot_incomplete")
    active = status.get("is_activated") is True and all(
        status.get(flag) is False for flag in ("is_exited", "is_resigned", "is_frozen", "is_unjoin")
    )
    return {
        "open_id": identifier(item, "open_id"),
        "employee_no": employee_no.strip(),
        "name": name.strip(),
        "department_ids": department_ids,
        "orders": orders,
        "job_title": job_title.strip(),
        "status": "ACTIVE" if active else "INACTIVE",
    }


def _add_unique(merged: dict, key: str, item: dict) -> None:
    previous = merged.get(item[key])
    if previous is not None and previous != item:
        raise FeishuError("snapshot_conflict")
    merged[item[key]] = item


class FeishuOrganizationClient(FeishuContactClient):
    def __init__(self, transport=None):
        super().__init__(transport=transport)
        self._custom_department_index: dict[str, dict] | None = None

    @sensitive_variables()
    def _call(self, method: str, url: str, *, params=None, payload=None) -> dict:
        with httpx.Client(timeout=20, follow_redirects=False, transport=self.transport) as client:
            token = self._json(
                client,
                "POST",
                TENANT_TOKEN_URL,
                json={
                    "app_id": settings.FEISHU_CLIENT_ID,
                    "app_secret": settings.FEISHU_CLIENT_SECRET,
                },
            )
            kwargs = {
                "headers": {
                    "Authorization": f"Bearer {identifier(token, 'tenant_access_token', 4096)}"
                },
                "params": params or {},
            }
            if payload is not None:
                kwargs["json"] = payload
            return self._json(client, method, url, **kwargs)

    def get_department(self, open_department_id: str) -> dict:
        response = self._call(
            "GET",
            DEPARTMENTS_URL + quote(open_department_id, safe=""),
            params={"department_id_type": "open_department_id", "user_id_type": "open_id"},
        )
        return _department(object_field(object_field(response, "data"), "department"))

    def get_department_by_custom_id(self, department_id: str) -> dict | None:
        # A generic non-zero GET result can mean permission failure, not absence.
        # The fully validated scope snapshot is a safer recovery probe for a custom ID.
        if self._custom_department_index is None:
            self._custom_department_index = {
                row["department_id"]: row
                for row in self.fetch_snapshot().departments
                if row["department_id"]
            }
        return self._custom_department_index.get(department_id)

    def create_department(self, payload: dict) -> dict:
        if not isinstance(payload, dict) or set(payload) - {
            "name",
            "parent_department_id",
            "department_id",
        }:
            raise ValueError("unsupported_department_field")
        response = self._call(
            "POST",
            DEPARTMENTS_URL.removesuffix("/"),
            params={"department_id_type": "open_department_id", "user_id_type": "open_id"},
            payload=payload,
        )
        created = _department(object_field(object_field(response, "data"), "department"))
        if self._custom_department_index is not None and created["department_id"]:
            self._custom_department_index[created["department_id"]] = created
        return created

    def patch_department(self, open_department_id: str, payload: dict) -> dict:
        if not isinstance(payload, dict) or set(payload) - {"name", "parent_department_id"}:
            raise ValueError("unsupported_department_field")
        response = self._call(
            "PATCH",
            DEPARTMENTS_URL + quote(open_department_id, safe=""),
            params={"department_id_type": "open_department_id", "user_id_type": "open_id"},
            payload=payload,
        )
        return _department(object_field(object_field(response, "data"), "department"))

    def get_user(self, open_id: str) -> dict:
        response = self._call(
            "GET",
            "https://open.feishu.cn/open-apis/contact/v3/users/" + quote(open_id, safe=""),
            params={"user_id_type": "open_id", "department_id_type": "open_department_id"},
        )
        return _user(object_field(object_field(response, "data"), "user"))

    def patch_user(self, open_id: str, payload: dict) -> dict:
        if not isinstance(payload, dict) or set(payload) - {"department_ids", "job_title"}:
            raise ValueError("unsupported_user_field")
        response = self._call(
            "PATCH",
            "https://open.feishu.cn/open-apis/contact/v3/users/" + quote(open_id, safe=""),
            params={"user_id_type": "open_id", "department_id_type": "open_department_id"},
            payload=payload,
        )
        return _user(object_field(object_field(response, "data"), "user"))

    @sensitive_variables()
    def list_job_titles(self) -> list[dict]:
        with httpx.Client(timeout=20, follow_redirects=False, transport=self.transport) as client:
            token = self._json(
                client,
                "POST",
                TENANT_TOKEN_URL,
                json={
                    "app_id": settings.FEISHU_CLIENT_ID,
                    "app_secret": settings.FEISHU_CLIENT_SECRET,
                },
            )
            headers = {"Authorization": f"Bearer {identifier(token, 'tenant_access_token', 4096)}"}
            return [
                _job_title(raw)
                for page in self._paged_items(client, headers, JOB_TITLES_URL, {})
                for raw in page
            ]

    @sensitive_variables()
    def fetch_snapshot(self) -> DirectorySnapshot:
        with httpx.Client(timeout=20, follow_redirects=False, transport=self.transport) as client:
            token = self._json(
                client,
                "POST",
                TENANT_TOKEN_URL,
                json={
                    "app_id": settings.FEISHU_CLIENT_ID,
                    "app_secret": settings.FEISHU_CLIENT_SECRET,
                },
            )
            headers = {"Authorization": f"Bearer {identifier(token, 'tenant_access_token', 4096)}"}
            scope_departments, scope_users = self._scope_ids(client, headers)
            departments: dict[str, dict] = {}
            queue: list[str] = []
            for department_id in scope_departments:
                response = self._json(
                    client,
                    "GET",
                    DEPARTMENTS_URL + quote(department_id, safe=""),
                    headers=headers,
                    params={"department_id_type": "department_id", "user_id_type": "open_id"},
                )
                item = _department(object_field(object_field(response, "data"), "department"))
                _add_unique(departments, "open_department_id", item)
                queue.append(item["open_department_id"])
            visited = set()
            while queue:
                parent_id = queue.pop(0)
                if parent_id in visited:
                    continue
                visited.add(parent_id)
                for page in self._paged_items(
                    client,
                    headers,
                    DEPARTMENTS_URL + quote(parent_id, safe="") + "/children",
                    {"department_id_type": "open_department_id", "user_id_type": "open_id"},
                ):
                    for raw in page:
                        item = _department(raw)
                        if item["parent_department_id"] != parent_id:
                            raise FeishuError("snapshot_conflict")
                        _add_unique(departments, "open_department_id", item)
                        queue.append(item["open_department_id"])
            titles: dict[str, dict] = {}
            for page in self._paged_items(client, headers, JOB_TITLES_URL, {}):
                for raw in page:
                    _add_unique(titles, "job_title_id", _job_title(raw))
            users: dict[str, dict] = {}
            for department_id in ["0", *sorted(departments)]:
                for page in self._paged_items(
                    client,
                    headers,
                    FIND_USERS_URL,
                    {
                        "department_id": department_id,
                        "department_id_type": "open_department_id",
                        "user_id_type": "open_id",
                    },
                ):
                    for raw in page:
                        _add_unique(users, "open_id", _user(raw))
            for offset in range(0, len(scope_users), 50):
                requested = set(scope_users[offset : offset + 50])
                response = self._json(
                    client,
                    "GET",
                    BATCH_USERS_URL,
                    headers=headers,
                    params={
                        "user_id_type": "open_id",
                        "department_id_type": "open_department_id",
                        "user_ids": sorted(requested),
                    },
                )
                data = object_field(response, "data")
                items = data.get("items")
                if not isinstance(items, list):
                    raise FeishuError("snapshot_incomplete")
                returned = set()
                for raw in items:
                    user = _user(raw)
                    returned.add(user["open_id"])
                    _add_unique(users, "open_id", user)
                if returned != requested:
                    raise FeishuError("snapshot_incomplete")
            scope = {"department_ids": sorted(scope_departments), "user_ids": sorted(scope_users)}
            ordered_departments = tuple(departments[key] for key in sorted(departments))
            ordered_titles = tuple(titles[key] for key in sorted(titles))
            ordered_users = tuple(users[key] for key in sorted(users))
            encoded = json.dumps(
                [scope, ordered_departments, ordered_titles, ordered_users],
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            return DirectorySnapshot(
                departments=ordered_departments,
                job_titles=ordered_titles,
                users=ordered_users,
                scope=scope,
                snapshot_hash=hashlib.sha256(encoded.encode()).hexdigest(),
            )
