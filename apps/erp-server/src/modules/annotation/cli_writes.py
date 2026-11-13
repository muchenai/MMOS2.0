"""Approved write inputs. Browser schema additions require an explicit CLI review."""

from copy import deepcopy

from pydantic import create_model, field_validator

from erp_server.business import StrictSchema

from .schemas import RequirementInput

_REQUIREMENT_CREATE_FIELDS = (
    "name",
    "source_text",
    "customer_id",
    "business_type",
    "pricing_method",
    "confidentiality_level",
    "business_tags",
    "domain_knowledge",
    "languages",
    "tool_capabilities",
    "rule_document_url",
    "claim_deadline",
    "expires_at",
    "personnel_profile",
    "headcount",
    "personnel_level",
    "expected_city",
    "resource_start_date",
    "resource_end_date",
    "target_efficiency",
    "target_accuracy",
    "accepts_part_time",
    "daily_hours",
    "requirement_code",
)


def _deadline(value):
    return RequirementInput.deadline_requires_timezone(value)


def _code(value):
    return RequirementInput.empty_code_uses_generated_value(value)


RequirementCreateInput = create_model(
    "RequirementCreateInput",
    __base__=StrictSchema,
    __validators__={
        "deadline": field_validator("expires_at")(_deadline),
        "code": field_validator("requirement_code", mode="before")(_code),
    },
    **{
        name: (
            RequirementInput.model_fields[name].annotation,
            deepcopy(RequirementInput.model_fields[name]),
        )
        for name in _REQUIREMENT_CREATE_FIELDS
    },
)
