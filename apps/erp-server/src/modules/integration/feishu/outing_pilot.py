"""Tenant API for a pinned, explicitly scoped outing test definition."""

import hashlib
import json
import re
from dataclasses import dataclass
from urllib.parse import quote
from uuid import UUID

import httpx
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from .approval_client import INSTANCE_URL, ApprovalReadError, FeishuApprovalClient, _identifier
from .approval_field_mapping import MAPPINGS
from .oauth_client import TENANT_TOKEN_URL
from .outing import OUTING_CODE, draft_outing_form

DEFINITION_URL = "https://open.feishu.cn/open-apis/approval/v4/approvals/"
DEFINITION_REQUIRED = "outing_test_definition_not_verified"
NOT_FOUND = 1390003
TERMINAL_STATES = {"APPROVED", "REJECTED", "CANCELED", "DELETED", "REVERTED"}


@dataclass(frozen=True, slots=True)
class PilotProfile:
    code: str
    definition_sha256: str
    applicant_id: int
    approver_id: int
    node_id: str


def pilot_profile():
    values = settings.FEISHU_OUTING_TEST
    if not isinstance(values, dict) or values.get("enabled") is not True:
        return None
    code, digest, applicant, approver, node = (
        values.get(key)
        for key in (
            "approval_code",
            "definition_sha256",
            "applicant_person_id",
            "approver_person_id",
            "approver_node_id",
        )
    )
    if (
        not isinstance(code, str)
        or not re.fullmatch(r"[A-F0-9-]{36}", code)
        or code
        in {
            OUTING_CODE,
            "DB1DF768-960A-4931-8AD7-9B33C330B5CC",
            "983AE0B1-8BD9-47D8-85CA-C9CE7C8CA119",
            "0E7CBCF2-DDE3-4E99-BF95-0349160D0920",
            *(mapping.approval_code for mapping in MAPPINGS.values()),
        }
        or not isinstance(digest, str)
        or not re.fullmatch(r"[a-f0-9]{64}", digest)
        or type(applicant) is not int
        or type(approver) is not int
        or applicant < 1
        or approver < 1
        or applicant == approver
        or not isinstance(node, str)
        or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", node)
    ):
        return None
    try:
        if str(UUID(code)).upper() != code:
            return None
    except ValueError:
        return None
    return PilotProfile(code, digest, applicant, approver, node)


def definition_fingerprint(data):
    snapshot = {
        key: data.get(key)
        for key in ("approval_name", "is_external", "status", "node_list", "viewers")
    }
    snapshot["form"] = json.loads(data["form"])
    return hashlib.sha256(
        json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _outing_option(data):
    form = json.loads(data["form"])
    if len(form) != 1 or form[0]["id"] != "widgetOutGroup" or form[0]["type"] != "outGroup":
        raise ValueError
    group = form[0]
    widgets = {widget["id"]: widget for widget in group["value"]}
    # The pilot covers the exact known time/reason form with an optional photo.
    shapes = {
        "Type": "radioV2",
        "Unit": "radioV2",
        "StartTime": "date",
        "EndTime": "date",
        "Interval": "radioV2",
        "Reason": "textarea",
        "Image": "image",
    }
    if (
        len(widgets) != len(group["value"])
        or set(widgets) != {"widgetOutGroup" + key for key in shapes}
        or any(widgets["widgetOutGroup" + key]["type"] != kind for key, kind in shapes.items())
        or widgets["widgetOutGroupImage"]["required"] is not False
    ):
        raise ValueError
    options = widgets["widgetOutGroupType"]["option"]
    if len(options) != 1 or options[0]["text"] != "因公外出":
        raise ValueError
    option = _identifier(options[0]["value"])
    if group["option"]["unitMap"].get(option) != "HOUR":
        raise ValueError
    return option


@sensitive_variables()
def verified_outing_option(data, profile, applicant, approver):
    try:
        if (
            not isinstance(data, dict)
            or data.get("is_external") is not False
            or data.get("status") != "ACTIVE"
        ):
            raise ValueError
        if (
            not data["approval_name"].startswith("【测试】")
            or definition_fingerprint(data) != profile.definition_sha256
        ):
            raise ValueError
        viewers = data["viewers"]
        if not viewers or any(viewer["type"] != "USER" for viewer in viewers):
            raise ValueError
        viewers = {viewer.get("user_id") or viewer.get("id") for viewer in viewers}
        if applicant not in viewers or not viewers <= {applicant, approver}:
            raise ValueError
        actions = [
            node for node in data["node_list"] if node.get("node_type") or node.get("need_approver")
        ]
        if len(actions) != 1:
            raise ValueError
        node = actions[0]
        if (
            (node.get("custom_node_id") or node.get("node_id")) != profile.node_id
            or node.get("need_approver") is not True
            or node.get("node_type") not in {"AND", "OR", "SEQUENTIAL"}
            or node.get("approver_chosen_multi") is not False
            or node.get("approver_chosen_range")
            != [{"approver_range_type": 2, "approver_range_ids": [approver]}]
        ):
            raise ValueError
        return _outing_option(data)
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        raise ApprovalReadError(DEFINITION_REQUIRED) from None


def _form_json(draft, option):
    form, _ = draft_outing_form(draft)
    form[0]["value"][0]["value"] = _identifier(option)
    return json.dumps(form, ensure_ascii=False, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class PilotInstance:
    code: str
    serial: str
    status: str
    approver_seen: bool


class FeishuOutingPilotClient(FeishuApprovalClient):
    @sensitive_variables()
    def _token(self, client):
        if not self.app.app_id or not self.app.app_secret:
            raise ApprovalReadError("approval_read_not_configured")
        value = self._json(
            client,
            "POST",
            TENANT_TOKEN_URL,
            json={
                "app_id": self.app.app_id,
                "app_secret": self.app.app_secret,
            },
        ).get("tenant_access_token")
        if not isinstance(value, str) or not value or len(value) > 4096:
            raise ApprovalReadError("approval_read_not_configured")
        return {"Authorization": "Bearer " + value}

    @sensitive_variables()
    def lookup(self, profile, request_uuid, applicant, approver):
        """Use the original stable UUID even when the create response was lost."""
        request_uuid = str(UUID(str(request_uuid)))
        with httpx.Client(timeout=10, follow_redirects=False, transport=self.transport) as client:
            headers = self._token(client)
            try:
                data = self._json(
                    client,
                    "GET",
                    INSTANCE_URL + request_uuid,
                    headers=headers,
                    params={"locale": "zh-CN", "user_id_type": "open_id"},
                ).get("data")
            except ApprovalReadError as error:
                if error.upstream_code == NOT_FOUND:
                    return None
                raise
        if (
            not isinstance(data, dict)
            or str(data.get("uuid", "")).lower() != request_uuid
            or data.get("approval_code") != profile.code
            or data.get("open_id") != applicant
            or data.get("status") not in TERMINAL_STATES - {"REVERTED"} | {"PENDING"}
            or type(data.get("reverted")) is not bool
        ):
            raise ApprovalReadError("outing_test_instance_mismatch")
        tasks = data.get("task_list", [])
        if (
            not isinstance(tasks, list)
            or len(tasks) > 200
            or any(not isinstance(task, dict) for task in tasks)
        ):
            raise ApprovalReadError("outing_test_instance_mismatch")
        recipients = {_identifier(task["open_id"]) for task in tasks if task.get("open_id")}
        if approver is not None and not recipients <= {approver}:
            raise ApprovalReadError("outing_test_instance_mismatch")
        serial = data.get("serial_number") or ""
        if serial and len(_identifier(serial)) > 64:
            raise ApprovalReadError("outing_test_instance_mismatch")
        return PilotInstance(
            _identifier(data.get("instance_code")),
            serial,
            "REVERTED" if data["reverted"] else data["status"],
            approver in recipients if approver is not None else bool(recipients),
        )

    @sensitive_variables()
    def verify_definition(self, profile, applicant, approver):
        return verified_outing_option(
            self.read_definition(profile.code), profile, applicant, approver
        )

    @sensitive_variables()
    def read_definition(self, code):
        with httpx.Client(timeout=10, follow_redirects=False, transport=self.transport) as client:
            headers = self._token(client)
            data = self._json(
                client,
                "GET",
                DEFINITION_URL + quote(code, safe=""),
                headers=headers,
                params={"locale": "zh-CN", "user_id_type": "open_id"},
            ).get("data")
        return data

    @sensitive_variables()
    def preview_outing(self, applicant, draft, option):
        with httpx.Client(timeout=10, follow_redirects=False, transport=self.transport) as client:
            headers = self._token(client)
            data = self._json(
                client,
                "POST",
                INSTANCE_URL + "preview",
                headers=headers,
                params={"user_id_type": "open_id"},
                json={
                    "approval_code": OUTING_CODE,
                    "user_id": applicant,
                    "form": _form_json(draft, option),
                },
            ).get("data")
        if not isinstance(data, dict) or not isinstance(data.get("preview_nodes"), list):
            raise ApprovalReadError(DEFINITION_REQUIRED)
        return data["preview_nodes"]

    @sensitive_variables()
    def create(self, profile, request_uuid, applicant, approver, draft, option, *, nodes=None):
        body = {
            "approval_code": profile.code,
            "uuid": str(UUID(str(request_uuid))),
            "open_id": applicant,
            "form": _form_json(draft, option),
        }
        if nodes is None:
            nodes = [{"key": profile.node_id, "value": [approver]}]
        if nodes:
            body["node_approver_open_id_list"] = nodes
        with httpx.Client(timeout=10, follow_redirects=False, transport=self.transport) as client:
            headers = self._token(client)
            data = self._json(
                client, "POST", INSTANCE_URL.rstrip("/"), headers=headers, json=body
            ).get("data")
        if not isinstance(data, dict):
            raise ApprovalReadError("outing_test_response_unknown")
        return _identifier(data.get("instance_code"))
