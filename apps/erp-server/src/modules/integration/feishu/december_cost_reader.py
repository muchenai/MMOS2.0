"""Read just the two approved views and the exact identity, label and price fields."""

import re
from types import SimpleNamespace

from django.conf import settings

from ..use_cases.personnel_source_preflight import _source, _valid_id
from .candidate_reader import field_metadata
from .contract_client import BitableViewReader

PEOPLE_TABLE, PEOPLE_VIEW = "tblgS8BD00FYBZrp", "vewghkCzdt"
RATE_TABLE, RATE_VIEW = "tblRW1JwkKPeFobO", "vewmWIMP5M"


def _cell_text(value):
    if value is None:
        return ""
    if isinstance(value, dict) and value.get("type") == 1 and "value" in value:
        value = value["value"]
        if value is None:
            return ""
    if isinstance(value, list):
        if all(isinstance(part, dict) and isinstance(part.get("text"), str) for part in value):
            value = "".join(part["text"] for part in value)
        elif len(value) == 1 and isinstance(value[0], str):
            value = value[0]
    if not isinstance(value, str):
        raise ValueError("field_value_invalid")
    return value.strip()


def project_cost_row(record_id, values, source):
    if source == "rates":
        return {"record_id": record_id, **{key: _cell_text(value) for key, value in values.items()}}
    number = values["employee_no"]
    if type(number) is int:
        number = str(number)
    number = _cell_text(number)
    if re.fullmatch(r"[0-9]{1,8}", number):
        number = "MCE" + number.zfill(8)
    accounts = values["open_id"] or []
    if not isinstance(accounts, list) or len(accounts) > 1:
        raise ValueError("employee_identity_ambiguous")
    open_id = ""
    if accounts:
        account = accounts[0]
        open_id = account.get("id") if isinstance(account, dict) else None
        if not _valid_id(open_id):
            raise ValueError("employee_identity_invalid")
    return {
        "record_id": record_id,
        "employee_no": number,
        "open_id": open_id,
        "label": _cell_text(values["label"]),
        "delivery_line": _cell_text(values["delivery_line"]),
    }


def read_cost_source(source, *, transport=None):
    config = _source(settings.FEISHU_PERSONNEL_SOURCE)
    if (config.table_id, config.view_id) != (PEOPLE_TABLE, PEOPLE_VIEW):
        raise ValueError("cost_source_configuration_mismatch")
    if source == "people":
        ids = {
            "employee_no": "fldymeHVQZ",
            "label": "fldXy4fTm4",
            "delivery_line": "fld6RgAglo",
            "open_id": config.anchor_fields["feishu_user"],
        }
        types = {"employee_no": 1005, "label": 20, "delivery_line": 3, "open_id": 11}
    else:
        config = SimpleNamespace(**{**vars(config), "table_id": RATE_TABLE, "view_id": RATE_VIEW})
        ids = {"label": "fldqIPAzOe", "rate": "fldkleyI0Q"}
        types = {"label": 1, "rate": 1}
    reader = BitableViewReader(config, app_profile="hr", transport=transport)
    columns = field_metadata(reader.fields(), ids, types)
    names = {key: column["field_name"] for key, column in columns.items()}
    rows = []
    for page in reader.record_pages(list(names.values())):
        for raw in page:
            record_id = raw.get("record_id") if isinstance(raw, dict) else None
            values = raw.get("fields") if isinstance(raw, dict) else None
            if not _valid_id(record_id) or not isinstance(values, dict):
                rows.append(
                    {
                        "record_id": record_id if _valid_id(record_id) else "",
                        "error": "source_row_invalid",
                    }
                )
                continue
            try:
                row = project_cost_row(
                    record_id, {key: values.get(name) for key, name in names.items()}, source
                )
            except ValueError as exc:
                row = {"record_id": record_id, "error": str(exc)}
            rows.append(row)
    return {
        key: getattr(config, key)
        for key in ("tenant_key", "app_id", "base_id", "table_id", "view_id")
    }, rows
