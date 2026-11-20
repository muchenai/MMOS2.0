"""Read only fixed, server-filtered slices and known Feishu candidate records."""

from collections import Counter
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

from ..use_cases.onboarding_candidate_preflight import BUSINESS_TZ, _arrival_date, _text, _valid_id
from .contract_client import _ROOT, BitableViewReader, ContractClientError

CANDIDATE_TYPES = {
    "name": 1,
    "recruitment_number": 1,
    "arrival_date": 5,
    "role": 3,
    "work_location": 3,
    "project": 3,
    "recruiter": 3,
    "department": 19,
    "first_day_status": 3,
    "second_day_status": 3,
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
        result.append(_condition(names["name"], "is", conditions["name"]))
    if not result:
        raise ContractClientError("candidate_filter_required")
    return result


def _lookup_department(value):
    if not isinstance(value, dict) or value.get("type") not in (1, 3):
        return None
    values = value.get("value")
    return _text(values[0]) if isinstance(values, list) and len(values) == 1 else None


class CandidateReader(BitableViewReader):
    def __init__(self, source, *, transport=None):
        super().__init__(
            SimpleNamespace(**source), app_profile="hr", transport=transport, table_only=True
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
        types = dict(CANDIDATE_TYPES)
        if "legacy_employee_no" in mapping:
            types["legacy_employee_no"] = 1
        columns = field_metadata(self.fields(), mapping, types)
        options = {}
        for key in ("role", "first_day_status"):
            props = columns[key].get("property")
            values = props.get("options") if isinstance(props, dict) else None
            if not isinstance(values, list):
                raise ContractClientError("candidate_mapping_changed")
            options[key] = {
                option["name"].strip()
                for option in values
                if isinstance(option, dict) and isinstance(option.get("name"), str)
            }
        if "兼职" not in options["role"] or "培训中" not in options["first_day_status"]:
            raise ContractClientError("candidate_mapping_changed")
        return {key: column["field_name"] for key, column in columns.items()}, options["role"]


def candidate_snapshot(raw, names):
    fields = raw.get("fields") if isinstance(raw, dict) else None
    if not isinstance(fields, dict):
        raise ContractClientError("candidate_source_record_invalid")
    snapshot = {}
    for key, name in names.items():
        value = fields.get(name)
        if key == "arrival_date":
            arrival = _arrival_date(value)
            value = arrival.isoformat() if arrival else None
        elif key == "department":
            value = _lookup_department(value)
        elif key == "first_day_status":
            value = value if isinstance(value, str) and len(value) <= 240 else None
        else:
            value = _text(value)
            size = 128 if key in {"name", "recruitment_number", "legacy_employee_no"} else 240
            if value and len(value) > size:
                value = None
        snapshot[key] = value
    return snapshot
