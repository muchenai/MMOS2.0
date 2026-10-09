import pytest
from pydantic import ValidationError

from modules.annotation.schemas import ApplicationUpdate, ProjectUpdate, RequirementInput


@pytest.mark.parametrize(
    "schema,base,field",
    [
        (
            RequirementInput,
            {"name": "需求", "customer_id": 1, "business_type": "标注"},
            "confidentiality_level",
        ),
        (ApplicationUpdate, {"version": 1}, "security_level"),
        (ProjectUpdate, {"version": 1}, "confidentiality_level"),
    ],
)
def test_security_writes_allow_only_four_levels_or_blank(schema, base, field):
    for value in ("", "L1", "L2", "L3", "L4"):
        assert getattr(schema(**base, **{field: value}), field) == value
    for value in ("内部-L2", "内部", "L5", "l2"):
        with pytest.raises(ValidationError):
            schema(**base, **{field: value})
