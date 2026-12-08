"""Translate immutable recruitment facts through verified integration identities."""

from datetime import datetime
from zoneinfo import ZoneInfo

from django.conf import settings

from ..feishu.apps import business_app
from ..feishu.bot_client import FeishuBotClient
from ..feishu.oauth_client import FeishuError
from ..feishu.recruitment_client import (
    NUMBER_FIELD_ID,
    FeishuRecruitmentClient,
    RecruitmentDeliveryError,
    encode_recruitment_url,
    field_type_matches,
    identifier,
)
from ..feishu.recruitment_fields import FIELDS
from ..models import FeishuPersonMapping


def _configuration():
    tenant = getattr(settings, "FEISHU_RECRUITMENT_TENANT_KEY", "")
    if not tenant or tenant not in settings.FEISHU_ALLOWED_TENANT_KEYS:
        raise RecruitmentDeliveryError("tenant_invalid", "招聘回写租户未配置或未获准")
    try:
        app = business_app("hr").require_credentials()
    except FeishuError:
        raise RecruitmentDeliveryError("configuration_invalid") from None
    return app.app_id, tenant


def _person(person_id, *, frozen=None):
    app_id, tenant = _configuration()
    mapping = (
        FeishuPersonMapping.objects.select_related("person")
        .filter(
            app_id=app_id,
            tenant__tenant_key=tenant,
            person_id=person_id,
        )
        .first()
    )
    if (
        not mapping
        or not identifier(mapping.user_id)
        or mapping.user_id.startswith(("ou_", "on_", "oc_"))
        or not mapping.employee_no_snapshot
        or mapping.employee_no_snapshot != mapping.person.employee_no
        or mapping.person.person_type != "INTERNAL"
        or not mapping.person.company_id
        or (
            frozen
            and frozen.get("employee_no")
            and frozen["employee_no"] != mapping.employee_no_snapshot
        )
    ):
        raise RecruitmentDeliveryError(
            "person_mapping_missing", f"人员 {person_id} 的招聘飞书映射缺失或失效"
        )
    return mapping


def _milliseconds(value):
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
        return int(parsed.timestamp() * 1000)
    except (ValueError, TypeError):
        raise RecruitmentDeliveryError("date_invalid") from None


SYNCABLE_OPTION_KEYS = {"position", "ownership", "hr", "work_locations", "department"}
CLEARABLE_FORM_KEYS = {
    "project_overview",
    "written_test",
    "test_answer",
    "test_reviewers",
    "byte_account",
    "confidentiality",
    "network_security",
    "workplace_details",
    "face_verification",
    "own_equipment",
    "remarks",
}


def prepare_recruitment_delivery(
    snapshot,
    hr_person_id=None,
    *,
    operation="",
    update_only=False,
    hr_snapshot=None,
    recruitment_request_id=None,
    sync_options=False,
):
    _configuration()
    if hr_snapshot and hr_person_id is not None and hr_snapshot.get("id") != hr_person_id:
        raise RecruitmentDeliveryError("snapshot_invalid", "招聘HR分配快照与人员标识不一致")
    values = {}
    full_form = (not operation and not update_only) or operation in {"CREATE", "RESUBMIT"}
    if operation in {"CREATE", "RESUBMIT"}:
        if operation == "CREATE" and hr_person_id is not None:
            hr = _person(hr_person_id, frozen=hr_snapshot)
            values["hr"] = (hr_snapshot or {}).get("name", hr.person.name)
            values["synchronized"] = "是"
        else:
            values["synchronized"] = "否"
    elif operation == "APPROVE":
        values["synchronized"] = "是"
    elif operation == "REJECT_FIELD":
        values["synchronized"] = "驳回"
    elif operation in {"ASSIGN", "REASSIGN"}:
        if hr_person_id is None:
            raise RecruitmentDeliveryError("snapshot_invalid", "招聘HR分配人员缺失")
        hr = _person(hr_person_id, frozen=hr_snapshot)
        values["hr"] = (hr_snapshot or {}).get("name", hr.person.name)
    elif not operation or operation == "UPDATE_HR":
        if hr_person_id is None:
            raise RecruitmentDeliveryError("snapshot_invalid", "招聘HR分配人员缺失")
        hr = _person(hr_person_id, frozen=hr_snapshot)
        values = {"hr": (hr_snapshot or {}).get("name", hr.person.name), "synchronized": "是"}
    else:
        raise RecruitmentDeliveryError("snapshot_invalid", f"不支持的招聘回写动作：{operation}")
    if full_form:
        try:
            values.update(snapshot["form"])
            applicant = snapshot["applicant"]
            values.update(
                {
                    "applicant": [{"id": _person(applicant["id"], frozen=applicant).user_id}],
                    "department": snapshot["department"]["name"],
                    "position": [snapshot["position"]["name"]],
                    "ownership": snapshot["ownership"]["name"]
                    if snapshot["ownership"]["type"] == "PROJECT"
                    else snapshot["position"]["name"],
                    "work_locations": [item["name"] for item in snapshot["work_locations"]],
                    "test_reviewers": [
                        {"id": _person(item["id"], frozen=item).user_id}
                        for item in snapshot["test_reviewers"]
                    ],
                    "submitted_at": snapshot["submitted_at"],
                }
            )
            if values["department"] == "智能产品方案部":
                values["department"] = "AI产品与应用部"
        except (KeyError, TypeError):
            raise RecruitmentDeliveryError("snapshot_invalid") from None
    client = FeishuRecruitmentClient()
    metadata = client.fields()
    by_id = {}
    for item in metadata:
        if not isinstance(item, dict) or not identifier(item.get("field_id")):
            raise RecruitmentDeliveryError("metadata_invalid")
        if item["field_id"] in by_id:
            raise RecruitmentDeliveryError("metadata_invalid")
        by_id[item["field_id"]] = item
    result = {}
    allowed_keys = set(values)
    for key, field_id, expected_type in FIELDS:
        if key not in allowed_keys and not (operation == "RESUBMIT" and key in CLEARABLE_FORM_KEYS):
            continue
        field = by_id.get(field_id)
        if (
            not field
            or not field_type_matches(field_id, expected_type, field.get("type"))
            or not field.get("field_name")
        ):
            raise RecruitmentDeliveryError(
                "field_mapping_invalid", f"招聘字段 {field_id} 缺失或类型变化"
            )
        field_type = field["type"]
        value = values.get(key)
        if value in (None, "", []):
            if operation == "RESUBMIT" and key in CLEARABLE_FORM_KEYS:
                result[field["field_name"]] = (
                    [] if field_type in (4, 11) else ("" if field_type == 1 else None)
                )
            continue
        if field_type in (3, 4):
            selected = [value] if field_type == 3 else value
            if not isinstance(selected, list) or not all(isinstance(v, str) for v in selected):
                raise RecruitmentDeliveryError("snapshot_invalid")
            selected = list(dict.fromkeys(selected))
            prop = field.get("property")
            options = prop.get("options") if isinstance(prop, dict) else None
            if not isinstance(options, list):
                raise RecruitmentDeliveryError("metadata_invalid")
            allowed = {option.get("name") for option in options if isinstance(option, dict)}
            missing = [v for v in selected if v not in allowed]
            if missing:
                if sync_options and key in SYNCABLE_OPTION_KEYS:
                    updated_field = client.ensure_field_options(field, missing)
                    by_id[field_id] = updated_field
                else:
                    raise RecruitmentDeliveryError(
                        "option_mapping_missing",
                        f"字段 {field_id} 缺少既有选项 {'、'.join(missing)}",
                    )
            value = selected[0] if field_type == 3 else selected
        elif field_type in (1, 15) and isinstance(value, list):
            value = "、".join(str(item) for item in value if item not in (None, ""))
        elif field_type == 5:
            value = _milliseconds(value)
        result[field["field_name"]] = encode_recruitment_url(value) if field_type == 15 else value
    number_field = by_id.get(NUMBER_FIELD_ID)
    if (
        operation in {"", "CREATE"}
        and not update_only
        and recruitment_request_id is not None
        and number_field
        and field_type_matches(NUMBER_FIELD_ID, 1, number_field.get("type"))
    ):
        result[number_field["field_name"]] = str(recruitment_request_id)
    return result


def send_recruitment_delivery(
    fields,
    *,
    client_token,
    record_id="",
    allow_form_update=False,
    before_send=None,
    on_written=None,
):
    _configuration()
    return FeishuRecruitmentClient().send(
        fields,
        client_token=client_token,
        record_id=record_id,
        allow_form_update=allow_form_update,
        before_send=before_send,
        on_written=on_written,
    )


def read_recruitment_delivery(fields, *, record_id, allow_form_update=False):
    _configuration()
    return FeishuRecruitmentClient().verify(
        fields, record_id=record_id, allow_form_update=allow_form_update
    )


def send_recruitment_comment(
    *,
    record_id,
    comment_text,
    existing_comment_id="",
    check_existing=False,
    known_comment_ids=(),
    before_send=None,
    on_written=None,
):
    _configuration()
    return FeishuRecruitmentClient().send_comment(
        record_id=record_id,
        comment_text=comment_text,
        existing_comment_id=existing_comment_id,
        check_existing=check_existing,
        known_comment_ids=known_comment_ids,
        before_send=before_send,
        on_written=on_written,
    )


def send_recruitment_failure_notification(person_id, text, *, message_key):
    recipient = _person(person_id)
    return FeishuBotClient("hr").send_text(recipient.user_id, text, message_key=message_key)
