"""Explicit external HTTP replacement, installed only by the owned E2E app."""

import json
import os
import re
from pathlib import Path
from uuid import UUID

import httpx
from django.apps import AppConfig


def fixture_path(*, require_sessions=True):
    database = os.environ.get("POSTGRES_DB", "")
    path = Path(os.environ["PROJECT_E2E_GROUP_PROTOCOL"]).resolve()
    sessions = Path(os.environ["PROJECT_E2E_FIXTURES"]).resolve()
    if (
        not re.fullmatch(r"erp_e2e_[0-9a-f]{32}", database)
        or path.parent.name != database
        or path.name != "group-protocol.json"
        or sessions != path.parent / "sessions.json"
    ):
        raise RuntimeError("Group protocol requires exact owned database and sessions")
    marker = json.loads((path.parent / "owner.json").read_text(encoding="utf-8"))
    pid = int(os.environ["PROJECT_E2E_RUNNER_PID"])
    if (
        pid <= 0
        or marker.get("database") != database
        or marker.get("runner_pid") != pid
        or (require_sessions and not sessions.is_file())
    ):
        raise RuntimeError("Group protocol requires exact runner PID proof")
    return path


def respond(request):
    path = fixture_path()
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("app_id") != "synthetic-project-e2e" or request.url.host != "open.feishu.cn":
        raise RuntimeError("Non-whitelisted group app or host")
    endpoint = request.url.path
    if endpoint == "/open-apis/auth/v3/tenant_access_token/internal" and request.method == "POST":
        if json.loads(request.content) != {
            "app_id": "synthetic-project-e2e",
            "app_secret": "synthetic-not-a-real-secret",
        }:
            raise RuntimeError("Non-synthetic group credentials")
        return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic-group-token"})
    if endpoint == "/open-apis/contact/v3/users/batch" and request.method == "GET":
        ids = request.url.params.get_list("user_ids")
        if not ids or not set(ids) <= set(payload["allowed_members"]):
            raise RuntimeError("Non-whitelisted member status read")
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "items": [
                        {"open_id": oid, "status": {"is_frozen": False, "is_resigned": False}}
                        for oid in ids
                    ]
                },
            },
        )
    prefix = "/open-apis/im/v1/chats"
    if endpoint == prefix and request.method == "POST":
        body = json.loads(request.content)
        UUID(request.url.params["uuid"])
        if (
            dict(request.url.params)
            != {"uuid": request.url.params["uuid"], "user_id_type": "open_id"}
            or set(body)
            != {"name", "owner_id", "user_id_list", "chat_mode", "chat_type", "group_message_type"}
            or body["chat_mode"] != "group"
            or body["chat_type"] != "private"
            or body["group_message_type"] != "chat"
            or not body["name"].startswith("合成")
            or body["owner_id"] not in payload["allowed_members"]
            or body["owner_id"] in body["user_id_list"]
            or not set(body["user_id_list"]) <= set(payload["allowed_members"])
        ):
            raise RuntimeError("Non-whitelisted group creation payload")
        chat_id = f"oc_synthetic_{len(payload['creates']) + 1}"
        payload["creates"].append({"uuid": request.url.params["uuid"], "chat_id": chat_id, **body})
        failure = payload.pop("fail_next", "")
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        if failure == "unknown":
            raise httpx.ReadTimeout("synthetic timeout")
        if failure == "reject":
            return httpx.Response(200, json={"code": 232025})
        return httpx.Response(200, json={"code": 0, "data": {"chat_id": chat_id}})
    chat = next(
        (
            row
            for row in payload["creates"]
            if endpoint == prefix + "/" + row["chat_id"]
            or endpoint.startswith(prefix + "/" + row["chat_id"] + "/")
        ),
        None,
    )
    if request.method != "GET" or chat is None:
        raise RuntimeError("Non-whitelisted group read operation")
    if endpoint.endswith("/is_in_chat"):
        data = {"is_in_chat": True}
    elif endpoint.endswith("/members"):
        all_members = [chat["owner_id"], *chat["user_id_list"]]
        second = request.url.params.get("page_token") == "synthetic-page2"
        members = all_members[1:] if second else all_members[:1]
        data = {
            "items": [
                {
                    "member_id": member,
                    "member_id_type": "open_id",
                    "tenant_key": "synthetic-project-tenant",
                }
                for member in members
            ],
            "has_more": not second and len(all_members) > 1,
            "page_token": "synthetic-page2",
        }
    elif endpoint == prefix + "/" + chat["chat_id"]:
        if request.url.params.get("user_id_type") != "open_id":
            raise RuntimeError("Non-whitelisted group info query")
        data = {
            "name": chat["name"],
            "owner_id": chat["owner_id"],
            "owner_id_type": "open_id",
            "tenant_key": "synthetic-project-tenant",
            "external": False,
            "chat_type": "private",
            "chat_mode": "group",
        }
    else:
        raise RuntimeError("Non-whitelisted group endpoint")
    payload.setdefault("reads", []).append(endpoint)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return httpx.Response(200, json={"code": 0, "data": data})


class GroupProtocolConfig(AppConfig):
    name = "group_protocol"
    label = "group_protocol_e2e"

    def ready(self):
        fixture_path(require_sessions=False)
        from modules.integration.feishu.project_group_client import (
            FeishuProjectGroupClient,
        )
        from modules.integration.use_cases import project_groups

        project_groups.group_client = lambda: FeishuProjectGroupClient(httpx.MockTransport(respond))
