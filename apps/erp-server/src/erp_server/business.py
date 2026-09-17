"""Small validation helpers shared by business entry points (no domain state)."""

from typing import Annotated

from ninja import Schema
from pydantic import ConfigDict, Field, StringConstraints, ValidationError

NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
PositiveId = Annotated[int, Field(gt=0)]


class StrictSchema(Schema):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Error(Schema):
    # Ninja emits a list for DTO validation; domain errors use a safe string.
    detail: str | list[dict]


ERRORS = {401: Error, 403: Error, 404: Error, 409: Error, 422: Error}


def validated(schema, data):
    from ninja.errors import HttpError

    try:
        return schema.model_validate(data).model_dump()
    except ValidationError:
        raise HttpError(422, "字段值不合法") from None
