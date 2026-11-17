import pytest

from modules.hr.use_cases.recruitment_import import validate_import_rows


def row(record_id="rec001"):
    return {
        "record_id": record_id,
        "external_number": "HC001",
        "applicant_user_id": 1,
        "applicant_person_id": 2,
        "department_id": 3,
        "position_id": 4,
        "ownership_type": "PROJECT",
        "ownership_id": 5,
        "hr_person_id": None,
        "submitted_at": "2026-11-01T09:00:00+08:00",
        "source_status": "进行中",
        "business_status": "ACTIVE",
        "migration_note": "原记录进行中，迁入保留原审批未知",
        "snapshot": {"form": {"headcount": 2, "deadline": "2026-11-30"}},
    }


def test_import_duplicate_external_id_rejected_not_merged():
    with pytest.raises(ValueError, match="重复"):
        validate_import_rows([row(), row()])


def test_import_requires_explicit_person_mapping_not_name_fallback():
    data = row()
    data.pop("applicant_person_id")
    data["applicant_name"] = "同名人员"
    with pytest.raises(ValueError, match="applicant_person_id"):
        validate_import_rows([data])


def test_import_requires_timezone_and_original_status():
    data = row()
    data["submitted_at"] = "2026-11-01 09:00:00"
    with pytest.raises(ValueError, match="时区"):
        validate_import_rows([data])


def test_import_never_accepts_unrecognized_status():
    data = row()
    data["source_status"] = "已审批"
    with pytest.raises(ValueError, match="来源状态"):
        validate_import_rows([data])


def test_import_requires_reviewed_state_no_automatic_approval_inference():
    data = row()
    data.pop("business_status")
    with pytest.raises(ValueError, match="业务状态"):
        validate_import_rows([data])


@pytest.mark.django_db
def test_history_import_is_idempotent_and_never_queues_delivery():
    from django.utils import timezone
    from tests.test_recruitment_requests import form_values

    from modules.hr.models import Person, RecruitmentDelivery, RecruitmentRequest
    from modules.hr.recruitment_schemas import RecruitmentForm
    from modules.hr.use_cases.recruitment_import import import_recruitment_history
    from modules.iam.models import User, UserPersonLink
    from modules.organization.models import Organization, Position

    admin = User.objects.create_superuser(username="import-admin", password="test")
    applicant = User.objects.create_user(username="import-applicant")
    person = Person.objects.create(name="历史申请人", employee_no="I-001")
    UserPersonLink.objects.create(user=applicant, person=person, created_by=admin)
    department = Organization.objects.create(
        organization_code="IMPORT-D", organization_name="历史部门"
    )
    position = Position.objects.create(position_code="IMPORT-P", position_name="历史岗位")
    form = form_values() | {
        "department_id": department.pk,
        "position_id": position.pk,
        "ownership_type": "DEPARTMENT",
        "ownership_id": department.pk,
    }
    source = row() | {
        "applicant_user_id": applicant.pk,
        "applicant_person_id": person.pk,
        "department_id": department.pk,
        "position_id": position.pk,
        "ownership_type": "DEPARTMENT",
        "ownership_id": department.pk,
        "submitted_at": timezone.now().isoformat(),
        "snapshot": {
            "form": RecruitmentForm(**form).model_dump(mode="json"),
            "applicant": {"id": person.pk, "name": "历史申请人"},
            "department": {"id": department.pk, "name": "历史部门"},
            "position": {"id": position.pk, "name": "历史岗位"},
            "ownership": {"id": department.pk, "name": "历史部门", "type": "DEPARTMENT"},
        },
    }
    assert import_recruitment_history(admin, [source])["applied"] is False
    assert RecruitmentRequest.objects.count() == 0
    assert import_recruitment_history(admin, [source], apply=True)["applied"] is True
    assert import_recruitment_history(admin, [source], apply=True)["items"][0]["result"] == "EXISTS"
    saved = RecruitmentRequest.objects.get()
    assert saved.external_record_id == "rec001"
    assert saved.events.get().action == "IMPORTED"
    assert saved.events.get().details["approval_history"] == "历史审批记录未提供"
    assert RecruitmentDelivery.objects.count() == 0
