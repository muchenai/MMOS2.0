"""Read only the confirmed employer-level columns of the approved signing view."""

from hashlib import sha256
from types import SimpleNamespace

from .apps import business_app
from .candidate_reader import field_metadata
from .contract_client import BitableViewReader, ContractClientError
from .onboarding_offer_client import IDENTIFIER

_SUPPORTED = {
    "task_id": {1},
    "flow_status": {1, 3},
    "recruitment_number": {1, 19},
    "employee_no": {1, 19},
}
_COMPANY_COLUMNS = {"task_id": "沐晨法大大任务ID", "flow_status": "沐晨流程状态"}


def _cell(value):
    if value is None or value == []:
        return ""
    if isinstance(value, str):
        if len(value.strip()) <= 128:
            return value.strip()
    elif (
        isinstance(value, dict)
        and value.get("type") in (1, 3)
        and isinstance(value.get("value"), list)
    ):
        return _cell(value["value"])
    elif isinstance(value, list) and len(value) == 1:
        item = value[0]
        if isinstance(item, str):
            return _cell(item)
        if (
            isinstance(item, dict)
            and item.get("type") == "text"
            and isinstance(item.get("text"), str)
        ):
            return _cell(item["text"])
    raise ContractClientError("signing_cell_ambiguous")


def read_signing_view(config, *, transport=None):
    location = ("tenant_key", "base_id", "table_id", "view_id")
    if (
        not isinstance(config, dict)
        or set(config) != {*location, "fields"}
        or any(
            not isinstance(config[k], str) or not IDENTIFIER.fullmatch(config[k]) for k in location
        )
    ):
        raise ContractClientError("signing_configuration_invalid")
    fields = config["fields"]
    if (
        not isinstance(fields, dict)
        or not {"task_id", "flow_status", "recruitment_number"}
        <= fields.keys()
        <= _SUPPORTED.keys()
    ):
        raise ContractClientError("signing_mapping_invalid")
    for key, bound in fields.items():
        if (
            not isinstance(bound, dict)
            or set(bound) != {"id", "type"}
            or not isinstance(bound["id"], str)
            or not IDENTIFIER.fullmatch(bound["id"])
            or type(bound["type"]) is not int
            or bound["type"] not in _SUPPORTED[key]
        ):
            raise ContractClientError("signing_mapping_invalid")
    ids = {k: v["id"] for k, v in fields.items()}
    if len(set(ids.values())) != len(ids):
        raise ContractClientError("signing_mapping_invalid")
    source = SimpleNamespace(**{k: config[k] for k in location}, app_id=business_app("hr").app_id)
    reader = BitableViewReader(source, app_profile="hr", transport=transport)
    metadata = field_metadata(reader.fields(), ids, {k: v["type"] for k, v in fields.items()})
    names = {k: v["field_name"] for k, v in metadata.items()}
    if any(names[key] != label for key, label in _COMPANY_COLUMNS.items()):
        raise ContractClientError("signing_employer_fields_unconfirmed")
    namespace = ":".join((source.tenant_key, source.base_id, source.table_id))
    prefix = "feishu-signing:" + sha256(namespace.encode()).hexdigest()[:24] + ":"
    rows = {}
    for page in reader.record_pages(list(names.values())):
        for record in page:
            record_id = record.get("record_id") if isinstance(record, dict) else None
            values = record.get("fields") if isinstance(record, dict) else None
            if (
                not isinstance(record_id, str)
                or not IDENTIFIER.fullmatch(record_id)
                or record_id in rows
                or not isinstance(values, dict)
            ):
                raise ContractClientError("signing_record_invalid")
            row = {k: _cell(values.get(name)) for k, name in names.items()}
            row.setdefault("employee_no", "")
            rows[record_id] = dict(source_record_key=prefix + record_id, **row)
    return list(rows.values())
