from pydantic import Field, StrictInt, field_validator

from erp_server.business import StrictSchema

from .directory_review import DirectoryConfirmInput


class DirectoryAccountSelection(StrictSchema):
    person_ids: list[StrictInt] = Field(min_length=1, max_length=100)

    @field_validator("person_ids")
    @classmethod
    def unique_positive(cls, values):
        if any(pk < 1 for pk in values) or len(set(values)) != len(values):
            raise ValueError("请选择不同的有效人员 ID")
        return sorted(values)


class DirectoryAccountConfirmInput(DirectoryAccountSelection, DirectoryConfirmInput):
    pass


class DirectoryAccountCandidate(StrictSchema):
    person_id: int
    employee_no: str
    name: str
    status: str


class DirectoryAccountPreviewOut(StrictSchema):
    batch_id: int
    version: int
    preview_digest: str
    can_confirm: bool
    execution_enabled: bool
    items: list[DirectoryAccountCandidate]


class DirectoryAccountConfirmOut(StrictSchema):
    confirmation_id: int
    accounts_created: int
    identities_bound: int
    people_linked: int
    ready: int
    replayed: bool
