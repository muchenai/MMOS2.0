"""Read the configured recruiting view using the tenant-verified HR Feishu app."""

import re
from hashlib import sha256
from types import SimpleNamespace

from .apps import business_app
from .contract_client import BitableViewReader, ContractClientError

IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,128}", re.ASCII)
SOURCE_FIELDS = (
    "tenant_key",
    "base_id",
    "table_id",
    "view_id",
    "recruitment_number_field_id",
    "issuer_employee_no_field_id",
)


class OfferSourceError(ValueError):
    pass


def _text_field(value, *, limit):
    if isinstance(value, list) and len(value) == 1 and isinstance(value[0], dict):
        value = value[0].get("text") if value[0].get("type") == "text" else None
        if not isinstance(value, str):
            raise OfferSourceError("offer_text_invalid")
    if not isinstance(value, str) or len(value.strip()) > limit:
        raise OfferSourceError("offer_text_invalid")
    return value.strip()


def read_onboarding_offers(config, *, transport=None):
    if set(config) != set(SOURCE_FIELDS) or any(
        not isinstance(config[key], str) or not IDENTIFIER.fullmatch(config[key])
        for key in SOURCE_FIELDS
    ):
        raise OfferSourceError("offer_source_configuration_invalid")
    number_id = config["recruitment_number_field_id"]
    issuer_id = config["issuer_employee_no_field_id"]
    if number_id == issuer_id:
        raise OfferSourceError("offer_source_configuration_invalid")

    source = SimpleNamespace(**config, app_id=business_app("hr").app_id)
    namespace = ":".join((source.tenant_key, source.base_id, source.table_id))
    prefix = f"feishu-offer:{sha256(namespace.encode()).hexdigest()[:24]}:"
    try:
        reader = BitableViewReader(source, app_profile="hr", transport=transport)
        fields = {
            field.get("field_id"): field
            for field in reader.fields()
            if isinstance(field, dict) and isinstance(field.get("field_id"), str)
        }
        names = [fields.get(field_id, {}) for field_id in (number_id, issuer_id)]
        if (
            any(
                field.get("type") != 1
                or not isinstance(field.get("field_name"), str)
                or not field["field_name"].strip()
                for field in names
            )
            or names[0]["field_name"] == names[1]["field_name"]
        ):
            raise OfferSourceError("offer_fields_not_verified")
        number_name, issuer_name = (field["field_name"] for field in names)
        rows = {}
        for page in reader.record_pages([number_name, issuer_name]):
            for item in page:
                ident = item.get("record_id") if isinstance(item, dict) else None
                values = item.get("fields") if isinstance(item, dict) else None
                if (
                    not isinstance(ident, str)
                    or not IDENTIFIER.fullmatch(ident)
                    or ident in rows
                    or not isinstance(values, dict)
                ):
                    raise OfferSourceError("offer_record_invalid")
                try:
                    number = _text_field(values.get(number_name, ""), limit=128)
                except OfferSourceError:
                    number = ""
                try:
                    issuer = _text_field(values.get(issuer_name, ""), limit=64)
                except OfferSourceError:
                    issuer = ""
                rows[ident] = (number, issuer)
    except ContractClientError as exc:
        raise OfferSourceError(str(exc).replace("contract_", "offer_")) from None
    return prefix, rows
