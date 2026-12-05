"""Only the approved candidate fields may be written by the training outbox."""

from decimal import Decimal
from urllib.parse import quote

from django.conf import settings

from ..feishu.candidate_reader import CandidateReader, field_metadata
from ..feishu.contract_client import ContractClientError
from .candidate_sync_config import current_candidate_sync_config


def write_candidate_training_source(source, record_id, values, *, transport=None):
    if not getattr(settings, "FEISHU_TRAINING_WRITE_ENABLED", False):
        raise ValueError("training_write_disabled")
    if not values or not set(values) <= {
        "first_day_status",
        "training_result",
        "source_subsidy_days",
        "source_checkout_status",
    }:
        raise ValueError("training_mapping_unavailable")
    try:
        config = current_candidate_sync_config()
        if source != config.source:
            raise ValueError("training_configuration_changed")
        reader = CandidateReader(config.table, transport=transport)
        mapping = {key: config.fields[key] for key in values}
        columns = field_metadata(
            reader.fields(),
            mapping,
            {
                "first_day_status": 3,
                "training_result": 3,
                "source_subsidy_days": 2,
                "source_checkout_status": 3,
            },
        )
        fields = {}
        for key, value in values.items():
            if key == "source_subsidy_days":
                fields[columns[key]["field_name"]] = float(Decimal(value))
            elif key == "source_checkout_status":
                if value != "已签退":
                    raise ValueError("training_mapping_unavailable")
                fields[columns[key]["field_name"]] = value
            else:
                if (
                    value not in {"培训中", "岗前培训中放弃", "通过", "淘汰"}
                    or key == "training_result"
                    and value not in {"通过", "淘汰"}
                ):
                    raise ValueError("training_mapping_unavailable")
                fields[columns[key]["field_name"]] = value
        reader._authenticate()
        response = reader._request(
            "PUT",
            reader._records_url + "/" + quote(record_id, safe=""),
            headers={"Authorization": f"Bearer {reader._token}"},
            json={"fields": fields},
        )
        record = response.get("data", {}).get("record", {})
        if record.get("record_id") != record_id:
            raise ValueError("training_source_unavailable")
    except (KeyError, ContractClientError):
        raise ValueError("training_mapping_unavailable") from None
