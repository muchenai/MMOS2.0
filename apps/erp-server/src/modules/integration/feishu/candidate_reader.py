"""Read only fixed, server-filtered slices and known Feishu candidate records."""

from collections import Counter
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace

from ..use_cases.onboarding_candidate_preflight import BUSINESS_TZ, _arrival_date, _text, _valid_id
from .contract_client import _ROOT, BitableViewReader, ContractClientError

CANDIDATE_TYPES = {
    "name": 1,
    "recruitment_number": 1,
    "email": 1,
    "phone": 13,
    "school": 1,
    "major": 1,
    "institution_level": 3,
    "graduation_year": 3,
    "education": 3,
    "source": 1,
    "role": 3,
    "capability_direction": 19,
    "training_plan": 3,
    "personnel_type": 3,
    "training_location": 3,
    "project": 3,
    "project_rank": 19,
    "project_owner": 19,
    "recruiter": 3,
    "recruiter_backup": 3,
    "recruiter_work_no": 19,
    "remark": 1,
    "source_employment_status": 19,
    "source_salary": 3,
    "recruitment_date": 5,
    "arrival_date": 5,
    "actual_arrival": 3,
    "first_day_status": 3,
    "training_result": 3,
    "source_subsidy_days": 2,
    "resume_attachment": 17,
    "english": 3,
    "minor_language_levels": 4,
    "minor_certificate": 17,
    "written_test": 17,
    "source_status": 3,
    "demand_reference": 19,
    "source_reminder": 3001,
    "department": 19,
    "recruitment_month": 20,
    "source_checkout_status": 3,
    "training_mentor": 19,
    "source_onboarding_score": 20,
    "source_hire_date": 5,
    "source_offer_action": 3001,
    "interview_registration": 21,
    "internal_referral": 3,
    "key_position": 19,
    "source_project_joined": 19,
    "group_link": 19,
    "personal_feishu_account": 11,
    "source_checkin_account": 19,
    "source_phone_check": 20,
    "work_location": 3,
    "source_message_status": 3,
    "source_created_date": 5,
    "source_ad_account": 1,
    "source_account_deleted": 1,
    "source_security_level": 19,
    "source_intern_salary_check": 20,
    "source_workstation": 1,
    "source_account_reminder": 3,
    "source_onboarding_status": 3,
    "delivery_line": 20,
    "source_person_link": 19,
    "source_created_at": 1001,
}
# Existing deployments used this key before the field was correctly named. It
# remains accepted in configuration so a rolling update can read old jobs.
LEGACY_CANDIDATE_TYPES = {"second_day_status": 3}
CORE_CANDIDATE_TYPES = {
    "name",
    "recruitment_number",
    "arrival_date",
    "role",
    "work_location",
    "project",
    "recruiter",
    "department",
    "first_day_status",
}
PAGE_SIZE = 50


def field_metadata(columns, mapping, field_types):
    columns = [column for column in columns if isinstance(column, dict)]
    ids = Counter(column.get("field_id") for column in columns)
    names = Counter(column.get("field_name") for column in columns)
    by_id = {column.get("field_id"): column for column in columns}
    result = {}
    for key, field_id in mapping.items():
        column = by_id.get(field_id, {})
        name = column.get("field_name")
        if (
            ids[field_id] != 1
            or not name
            or names[name] != 1
            or column.get("type") != field_types[key]
        ):
            raise ContractClientError("candidate_mapping_changed")
        result[key] = column
    return result


def _condition(field, operator, *value):
    return {"field_name": field, "operator": operator, "value": list(value)}


def source_conditions(names, kind, day, conditions):
    def milliseconds(day):
        return int(datetime.combine(day, time.min, tzinfo=BUSINESS_TZ).timestamp() * 1000)

    result = []
    if kind == "regular" or conditions.get("arrival_from"):
        start = day if kind == "regular" else date.fromisoformat(conditions["arrival_from"])
        through = day if kind == "regular" else date.fromisoformat(conditions["arrival_through"])
        result = [
            _condition(
                names["arrival_date"], "isGreater", "ExactDate", str(milliseconds(start) - 1)
            ),
            _condition(
                names["arrival_date"],
                "isLess",
                "ExactDate",
                str(milliseconds(through + timedelta(days=1))),
            ),
        ]
    if kind == "regular":
        result.append(_condition(names["first_day_status"], "is", "培训中"))
    if conditions.get("name"):
        result.append(_condition(names["name"], "contains", conditions["name"]))
    if not result:
        raise ContractClientError("candidate_filter_required")
    return result


def _people(value):
    if not isinstance(value, list):
        raise ContractClientError("candidate_source_record_invalid")
    result = []
    for person in value:
        if not isinstance(person, dict) or not _valid_id(person.get("id")):
            raise ContractClientError("candidate_source_record_invalid")
        result.append({"id": person["id"], "name": person.get("name") or person["id"]})
    return result


def _attachments(value):
    if not isinstance(value, list):
        raise ContractClientError("candidate_source_record_invalid")
    result = []
    for item in value:
        if not isinstance(item, dict) or not _valid_id(item.get("file_token")):
            raise ContractClientError("candidate_source_record_invalid")
        entry = {key: item.get(key) for key in ("file_token", "name", "type", "size")}
        if type(item.get("upload_time")) is int and item["upload_time"] > 0:
            entry["upload_time"] = item["upload_time"]
        result.append(entry)
    return result


def _normalize(value, field_type):
    if value is None:
        return None
    if field_type in (19, 20):
        if not isinstance(value, dict) or type(value.get("type")) is not int:
            raise ContractClientError("candidate_source_record_invalid")
        values = value.get("value")
        if values is None:
            return None
        if not isinstance(values, list) or value["type"] in (19, 20):
            raise ContractClientError("candidate_source_record_invalid")
        if value["type"] == 11:
            return _people(values)
        if value["type"] == 17:
            return _attachments(values)
        return [_normalize(item, value["type"]) for item in values]
    if field_type in (5, 1001):
        parsed = _arrival_date(value)
        if parsed is None:
            raise ContractClientError("candidate_source_record_invalid")
        if field_type == 1001:
            return datetime.fromtimestamp(value / 1000, tz=BUSINESS_TZ).isoformat()
        return parsed.isoformat()
    if field_type == 17:
        return _attachments(value)
    if field_type == 11:
        # Lookup user values contain an individual person object at each position.
        return _people(value if isinstance(value, list) else [value])
    if field_type == 21:
        if not isinstance(value, dict):
            raise ContractClientError("candidate_source_record_invalid")
        linked = value.get("link_record_ids") or []
        if not isinstance(linked, list) or not all(_valid_id(item) for item in linked):
            raise ContractClientError("candidate_source_record_invalid")
        return {"linked_record_ids": linked}
    if field_type == 4:
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise ContractClientError("candidate_source_record_invalid")
        return list(value)
    if field_type == 2:
        if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
            raise ContractClientError("candidate_source_record_invalid")
        return str(value)
    if field_type == 15 and isinstance(value, dict):
        return {key: value[key] for key in ("text", "link") if isinstance(value.get(key), str)}
    if field_type == 7 and type(value) is bool:
        return value
    if isinstance(value, dict) and isinstance(value.get("text"), str):
        return value["text"]
    if field_type == 3001:
        return None  # Button definitions are retained in the mapping, never executed.
    result = _text(value)
    if result is None and value not in ("", []):
        raise ContractClientError("candidate_source_record_invalid")
    return result


class CandidateReader(BitableViewReader):
    def __init__(self, source, *, transport=None, timeout=15):
        super().__init__(
            SimpleNamespace(**source),
            app_profile="hr",
            transport=transport,
            table_only=True,
            timeout=timeout,
        )

    @property
    def _records_url(self):
        return f"{_ROOT}bitable/v1/apps/{self.base}/tables/{self.table}/records"

    def _read(self, suffix, body, params=None):
        self._authenticate()
        response = self._request(
            "POST",
            self._records_url + suffix,
            json=body,
            params=params,
            headers={"Authorization": f"Bearer {self._token}"},
        )
        data = response.get("data")
        if not isinstance(data, dict):
            raise ContractClientError("candidate_source_response_invalid")
        return data

    def search_page(
        self, names, conditions, *, cursor="", page_size=PAGE_SIZE, automatic_fields=True
    ):
        if not conditions:
            raise ContractClientError("candidate_filter_required")
        params = {"page_size": page_size}
        if cursor:
            params["page_token"] = cursor
        data = self._read(
            "/search",
            {
                "field_names": names,
                "automatic_fields": automatic_fields,
                "filter": {"conjunction": "and", "conditions": conditions},
            },
            params,
        )
        items, has_more, total = data.get("items"), data.get("has_more"), data.get("total")
        next_cursor = data.get("page_token")
        if (
            not isinstance(items, list)
            or len(items) > page_size
            or type(has_more) is not bool
            or type(total) is not int
            or total < len(items)
            or (
                has_more
                and (
                    not items
                    or not isinstance(next_cursor, str)
                    or not 1 <= len(next_cursor) <= 1024
                )
            )
        ):
            raise ContractClientError("candidate_pagination_invalid")
        return items, next_cursor if has_more else "", total

    def known_records(self, record_ids):
        if not record_ids or not all(_valid_id(record_id) for record_id in record_ids):
            raise ContractClientError("candidate_source_record_invalid")
        data = self._read("/batch_get", {"record_ids": record_ids, "automatic_fields": True})
        items = data.get("records")
        if not isinstance(items, list) or len(items) > len(record_ids):
            raise ContractClientError("candidate_source_response_invalid")
        seen = set()
        for item in items:
            record_id = item.get("record_id") if isinstance(item, dict) else None
            if record_id not in record_ids or record_id in seen:
                raise ContractClientError("candidate_source_response_invalid")
            seen.add(record_id)
        return items

    def number_hits(self, name, value):
        rows, cursor, total = self.search_page(
            [name], [_condition(name, "is", value)], page_size=2, automatic_fields=False
        )
        ids = set()
        for row in rows:
            record_id = row.get("record_id") if isinstance(row, dict) else None
            fields = row.get("fields") if isinstance(row, dict) else None
            if (
                not _valid_id(record_id)
                or record_id in ids
                or not isinstance(fields, dict)
                or _text(fields.get(name)) != value
            ):
                raise ContractClientError("candidate_number_lookup_invalid")
            ids.add(record_id)
        if not (len(ids) == 2 or (len(ids) == total and not cursor)):
            raise ContractClientError("candidate_number_lookup_incomplete")
        return ids

    def verify_candidate_schema(self, mapping):
        mapping = dict(mapping)
        if "training_result" not in mapping and "second_day_status" in mapping:
            mapping["training_result"] = mapping.pop("second_day_status")
        types = {key: CANDIDATE_TYPES.get(key, LEGACY_CANDIDATE_TYPES.get(key)) for key in mapping}
        if "legacy_employee_no" in mapping:
            types["legacy_employee_no"] = 1
        columns = field_metadata(self.fields(), mapping, types)
        options = {}
        for key in ("role", "first_day_status", "personnel_type"):
            if key not in columns:
                continue
            props = columns[key].get("property")
            values = props.get("options") if isinstance(props, dict) else None
            if not isinstance(values, list):
                raise ContractClientError("candidate_mapping_changed")
            options[key] = {
                option["name"].strip()
                for option in values
                if isinstance(option, dict) and isinstance(option.get("name"), str)
            }
        if (
            "兼职" not in options["role"]
            or "培训中" not in options["first_day_status"]
            or (
                "personnel_type" in options
                and not {"兼职劳务", "全职"}.issubset(options["personnel_type"])
            )
        ):
            raise ContractClientError("candidate_mapping_changed")
        return {key: column["field_name"] for key, column in columns.items()}, options["role"]


def candidate_snapshot(raw, names):
    fields = raw.get("fields") if isinstance(raw, dict) else None
    if not isinstance(fields, dict):
        raise ContractClientError("candidate_source_record_invalid")
    names = dict(names)
    if "training_result" not in names and "second_day_status" in names:
        names["training_result"] = names.pop("second_day_status")
    snapshot = {}
    for key, name in names.items():
        value = _normalize(fields.get(name), CANDIDATE_TYPES.get(key, 1))
        if key == "first_day_status" and isinstance(fields.get(name), str):
            value = fields[name]
        # These labels are used as exact identifiers by existing HR callers.
        if key == "department" and isinstance(value, list) and len(value) == 1:
            value = value[0]
        if (
            key in {"name", "recruitment_number", "legacy_employee_no"}
            and value is not None
            and (not isinstance(value, str) or len(value) > 128)
        ):
            raise ContractClientError("candidate_source_record_invalid")
        snapshot[key] = value
    return snapshot
