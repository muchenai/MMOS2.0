import pytest
from pydantic import ValidationError

from modules.annotation.schemas import ApplicationUpdate


def test_ordinary_application_rejects_removed_main_project_name():
    assert "main_project_name" not in ApplicationUpdate.model_json_schema()["properties"]
    with pytest.raises(ValidationError) as error:
        ApplicationUpdate(version=1, main_project_name="旧手填主项目")
    assert error.value.errors()[0]["type"] == "extra_forbidden"


def test_application_contract_no_longer_exposes_risk_level():
    assert "risk_level" not in ApplicationUpdate.model_json_schema()["properties"]
    assert ApplicationUpdate(version=1, project_name="申请").project_name == "申请"


def test_application_uses_person_ids_not_free_text_or_purpose():
    fields = ApplicationUpdate.model_json_schema()["properties"]
    for field in ("pa", "qa_lead", "deputy_pm", "mentor_pm"):
        assert field not in fields
        assert f"{field}_ids" in fields if field in {"pa", "qa_lead"} else f"{field}_id" in fields
    assert "purpose" not in fields
