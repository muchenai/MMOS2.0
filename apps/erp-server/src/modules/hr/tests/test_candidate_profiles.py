import json
from datetime import timedelta
from pathlib import Path

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.hr import services
from modules.hr.candidate_fields import GROUPS, SOURCE_KEYS
from modules.hr.candidate_schemas import CandidateDetail
from modules.hr.models import (
    Candidate,
    CandidateNumberReservation,
    CandidateSourceRecord,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    Person,
)
from modules.hr.use_cases import formal_candidate_queries as queries
from modules.iam.models import FeishuIdentity, User
from modules.integration import services as integration_services
from modules.integration.feishu.candidate_reader import CANDIDATE_TYPES

from .test_formal_candidates import initialize, submit, user_with


@pytest.fixture(autouse=True)
def enabled(settings):
    settings.HR_ONBOARDING_ENABLED = True
    settings.HR_ONBOARDING_SIMULATION_ENABLED = False
    settings.ONBOARDING_MATERIALS_ENABLED = True


def test_confirmed_source_registry_preserves_baseline_and_excludes_copy_fields():
    mapping = json.loads(
        (Path(__file__).resolve().parents[6] / "deploy/config/candidate-fields.json").read_text()
    )
    assert set(mapping) == set(CANDIDATE_TYPES) == SOURCE_KEYS
    assert len(mapping) == 66  # 65 historical fields, plus the current created-time field.
    assert not set(mapping.values()) & {
        "fldv0tv9Pk",
        "fld02gkGDq",
        "fldOpeJ3ZK",
        "fldwIIkf5v",
        "fldmru3o4E",
    }


@pytest.mark.django_db
def test_source_roundtrip_groups_and_restricted_values(django_user_model):
    actor = user_with(
        django_user_model, "profile-reader", "view_candidate", "manage_candidate_training_scope"
    )
    facts = {
        **dict.fromkeys(SOURCE_KEYS),
        "school": "测试大学",
        "major": "软件工程",
        "phone": "13800000000",
        "remark": "备注" * 200,
        "training_result": "淘汰",
        "source_subsidy_days": "0",
        "source_salary": "salary-private",
        "source_intern_salary_check": "salary-check-private",
        "minor_language_levels": ["B2", "C1"],
        "project_owner": [{"id": "ou_owner", "name": "负责人"}],
        "resume_attachment": [{"file_token": "file_private", "name": "resume.pdf", "size": 8}],
    }
    for key in ("name", "role", "arrival_date", "first_day_status", "recruitment_number"):
        facts.pop(key)
    submit("profile-record", **facts)
    candidate = Candidate.objects.get()
    source = candidate.formal_source
    assert len(source.snapshot) == 66
    assert source.snapshot["source_subsidy_days"] == "0"
    assert source.snapshot["remark"] == "备注" * 200

    detail = services.candidate_detail(actor, candidate.pk)
    CandidateDetail.model_validate(detail)
    assert [group["label"] for group in detail["detail_groups"]] == [label for _, label in GROUPS]
    serialized = json.dumps(detail, default=str)
    assert "salary-private" not in serialized
    assert "file_private" not in serialized
    assert "salary-check-private" not in serialized
    assert detail["source"]["school"] == "测试大学"
    assert detail["source"]["minor_language_levels"] == ["B2", "C1"]
    assert detail["training_result"] is None
    assert detail["source_training_result"] == "淘汰"
    training = next(g for g in detail["detail_groups"] if g["key"] == "training")
    result = next(f for f in training["fields"] if f["key"] == "training_result")
    assert result["value"] is None and result["source_value"] == "淘汰"

    actor.user_permissions.add(
        *actor.user_permissions.model.objects.filter(
            content_type__app_label="hr", codename="view_onboardingmaterialintake"
        )
    )
    actor = User.objects.get(pk=actor.pk)
    detail = services.candidate_detail(actor, candidate.pk)
    file = detail["source"]["resume_attachment"][0]
    assert file["name"] == "resume.pdf"
    assert file["download_path"].startswith(f"/api/v1/hr/candidates/{candidate.pk}/attachments/")
    assert "file_private" not in json.dumps(detail, default=str)


@pytest.mark.django_db
def test_historical_detail_reads_one_record_without_overwriting_local_facts(
    django_user_model, monkeypatch
):
    actor = user_with(
        django_user_model,
        "live-profile",
        "view_candidate",
        "change_candidate",
        "manage_candidate_training_scope",
    )
    submit("history-profile", phone="old-phone", second_day_status="通过", school="原学校")
    candidate = Candidate.objects.get()
    # Local assessment is independent of the original source result.
    services.record_local_training_pass(actor, candidate.pk, day=1)
    services.record_local_training_pass(actor, candidate.pk, day=2)
    candidate.refresh_from_db()
    before = candidate.details.copy()
    snapshot = candidate.formal_source.snapshot.copy()
    calls = []

    def read(source, record_id):
        calls.append((source, record_id))
        return {
            "snapshot": {**snapshot, "school": "实时学校", "training_result": "淘汰"},
            "mapping_version": 2,
            "read_at": timezone.now(),
        }

    monkeypatch.setattr(queries.integration_services, "read_candidate_source", read)
    detail = services.candidate_detail(actor, candidate.pk, refresh_source=True)
    assert calls == [(candidate.formal_source.source, "history-profile")]
    assert detail["source_read"]["state"] == "live"
    assert detail["source"]["school"] == "实时学校"
    assert "second_day_status" not in detail["source"]
    assert detail["training_result"] == "通过"
    candidate.refresh_from_db()
    assert candidate.details == before
    assert candidate.formal_source.snapshot == snapshot

    def unavailable(*args):
        raise ValueError("candidate_source_unavailable")

    monkeypatch.setattr(queries.integration_services, "read_candidate_source", unavailable)
    detail = services.candidate_detail(actor, candidate.pk, refresh_source=True)
    assert detail["source_read"]["state"] == "failed"
    assert detail["source"]["school"] == "原学校"
    assert detail["training_result"] == "通过"


@pytest.mark.django_db
def test_rejected_profile_and_revoked_permission_do_not_return_source_values(
    django_user_model, monkeypatch
):
    actor = user_with(
        django_user_model, "profile-denied", "view_candidate", "manage_candidate_training_scope"
    )
    outsider = user_with(django_user_model, "profile-outsider")
    submit("protected-profile", phone="private-phone")
    candidate = Candidate.objects.get()
    called = []

    def read(*args):
        called.append(args)
        actor.user_permissions.clear()
        return {
            "snapshot": candidate.formal_source.snapshot,
            "mapping_version": 2,
            "read_at": timezone.now(),
        }

    monkeypatch.setattr(queries.integration_services, "read_candidate_source", read)
    with pytest.raises(PermissionDenied):
        services.candidate_detail(outsider, candidate.pk, refresh_source=True)
    assert not called
    with pytest.raises(PermissionDenied):
        services.candidate_detail(actor, candidate.pk, refresh_source=True)
    assert len(called) == 1
    assert CandidateSourceRecord.objects.get().snapshot["phone"] == "private-phone"


@pytest.mark.django_db
def test_empty_source_does_not_clear_retained_profile_or_local_assessment(django_user_model):
    actor = user_with(
        django_user_model,
        "retain-profile",
        "view_candidate",
        "change_candidate",
        "manage_candidate_training_scope",
    )
    submit("retain-profile", school="有效学校", phone="saved-phone", source_subsidy_days="0")
    candidate = Candidate.objects.get()
    services.record_local_training_pass(actor, candidate.pk, day=1)
    services.record_local_training_pass(
        actor, candidate.pk, day=2, outcome="eliminated", subsidy_days="0"
    )
    candidate.refresh_from_db()
    training = candidate.details["local_training"].copy()
    submit(
        "retain-profile",
        mode="refresh",
        batch=2,
        school=None,
        phone=None,
        training_result="通过",
        source_subsidy_days=None,
    )
    candidate.refresh_from_db()
    assert candidate.details["local_training"] == training
    assert candidate.details["source_profile"]["source_subsidy_days"] == "0"
    detail = services.candidate_detail(actor, candidate.pk)
    assert detail["training_result"] == "淘汰"
    education = next(g for g in detail["detail_groups"] if g["key"] == "education")
    school = next(f for f in education["fields"] if f["key"] == "school")
    assert school["value"] == "有效学校"
    assert school["source_value"] is None


def login(client, actor):
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()


@pytest.mark.django_db
def test_http_detail_and_attachment_check_independent_permissions(client, settings, monkeypatch):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="candidate-profile-http")
    grant_operation(person, "hr.view_onboarding_candidates")
    grant_operation(person, "hr.manage_onboarding_candidate_scope")
    submit("http-profile", school="HTTP验证学校")
    candidate = Candidate.objects.get()
    retired = {"revisions": [{"source_salary": "retired-pay", "bank": {"account": "retired-bank"}}]}
    source = candidate.formal_source
    source.snapshot["retired_internal_fields"] = retired
    source.snapshot["training_result"] = retired
    source.snapshot["project_owner"] = [{"id": "owner-test", "name": "负责人", "retired": retired}]
    source.save(update_fields=["snapshot"])
    candidate.details["source_profile"]["retired_internal_fields"] = retired
    candidate.details["interview_registration"] = {
        "linked_record_ids": ["test-interview"],
        "retired": retired,
    }
    candidate.save(update_fields=["details"])
    login(client, actor)
    monkeypatch.setattr(
        queries.integration_services,
        "read_candidate_source",
        lambda *args: {
            "snapshot": candidate.formal_source.snapshot,
            "mapping_version": 2,
            "read_at": timezone.now(),
        },
    )
    url = f"/api/v1/hr/candidates/{candidate.pk}"
    for refresh, expected_state in (("false", "cached"), ("true", "live")):
        response = client.get(url, {"refresh_source": refresh})
        assert response.status_code == 200
        detail = response.json()
        assert detail["source"]["school"] == "HTTP验证学校"
        assert detail["source_training_result"] is None
        assert detail["source"]["project_owner"] == [{"id": "owner-test", "name": "负责人"}]
        interview = next(
            f
            for g in detail["detail_groups"]
            for f in g["fields"]
            if f["key"] == "interview_registration"
        )
        assert interview["value"] == {"linked_record_ids": ["test-interview"]}
        assert detail["source_read"]["state"] == expected_state
        assert response["Cache-Control"] == "private, no-store"
        assert all(
            value not in response.content
            for value in (b"retired_internal_fields", b"retired-pay", b"retired-bank")
        )
    source.refresh_from_db()
    assert source.snapshot["retired_internal_fields"] == retired
    path = f"{url}/attachments/resume_attachment/{'a' * 64}"
    reads = []

    def download(*args):
        reads.append(args)
        return {"content": b"candidate-file", "name": "resume.pdf"}

    monkeypatch.setattr(integration_services, "read_candidate_attachment", download)
    assert client.get(path).status_code == 403
    assert not reads
    grant_operation(person, "hr.review_onboarding_materials")
    response = client.get(path)
    assert response.status_code == 200
    assert b"".join(response.streaming_content) == b"candidate-file"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["Cache-Control"] == "private, no-store"
    assert len(reads) == 1


@pytest.fixture
def salary_candidate(settings):
    activate_granular_permissions()
    actor, operator = create_ready_actor(settings, suffix="candidate-salary")
    for code in (
        "hr.view_onboarding_candidates",
        "hr.manage_onboarding_candidate_scope",
        "payroll.view_current_position_costs",
        "hr.record_renewal_salary",
    ):
        grant_operation(operator, code)
    submit(
        "pay-record", source_salary="candidate-pay", source_intern_salary_check="candidate-check"
    )
    candidate = Candidate.objects.get()
    employee = Person.objects.create(name=candidate.details["name"], employee_no="MCE00001234")
    candidate.details["employee_no"] = employee.employee_no
    candidate.details["person_id"] = employee.pk
    candidate.save(update_fields=["details"])
    return actor, operator, candidate, employee


def register_salary_candidate(candidate, employee):
    case = PendingOnboarding.objects.create(
        person=employee,
        details={
            "formal_candidate_source": candidate.source_key,
            "local_training_candidate_id": candidate.pk,
            "employee_no": employee.employee_no,
            "recruitment_number": candidate.details["recruitment_number"],
        },
    )
    reservation = CandidateNumberReservation.objects.create(
        person=employee,
        source_key=candidate.source_key,
        employee_no=employee.employee_no,
        sequence=1234,
    )
    receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="test-candidate-admission",
        candidate=candidate,
        onboarding=case,
        bound_person=employee,
        recruitment_number=case.details["recruitment_number"],
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
    )
    case.details["formal_registration"] = {
        "state": "registered",
        "person_id": employee.pk,
        "receipt_id": receipt.pk,
    }
    case.save(update_fields=["details"])
    return reservation, receipt


def live_candidate(candidate, **changes):
    return {
        "snapshot": {**candidate.formal_source.snapshot, "source_salary": "live-pay", **changes},
        "read_at": timezone.now(),
        "mapping_version": 1,
    }


def assert_salary_hidden(detail):
    assert "source_salary" not in detail["source"]
    assert "source_intern_salary_check" not in detail["source"]
    fields = [
        f
        for group in detail["detail_groups"]
        for f in group["fields"]
        if f["key"] in {"source_salary", "source_intern_salary_check"}
    ]
    assert len(fields) == 2
    assert all(f["redacted"] and f["value"] is None and f["source_value"] is None for f in fields)
    serialized = json.dumps(detail, default=str)
    assert all(
        value not in serialized for value in ("candidate-pay", "candidate-check", "live-pay")
    )


@pytest.mark.django_db
def test_candidate_salary_uses_registered_person_and_current_field_scope(
    salary_candidate, monkeypatch
):
    actor, operator, candidate, employee = salary_candidate
    people_grant = grant_operation(operator, "hr.view_people")
    salary_grant = grant_operation(operator, "hr.view_person_salary")
    monkeypatch.setattr(
        queries.integration_services,
        "read_candidate_source",
        lambda *args: live_candidate(candidate),
    )

    def check_hidden(*, refresh=False):
        detail = services.candidate_detail(actor, candidate.pk, refresh_source=refresh)
        assert detail["name"] == employee.name
        assert_salary_hidden(detail)

    check_hidden(refresh=True)
    reservation, _ = register_salary_candidate(candidate, employee)
    detail = services.candidate_detail(actor, candidate.pk, refresh_source=True)
    assert detail["source"]["source_salary"] == "live-pay"
    assert detail["source"]["source_intern_salary_check"] == "candidate-check"
    pay = next(
        f for g in detail["detail_groups"] for f in g["fields"] if f["key"] == "source_salary"
    )
    assert pay["value"] == pay["source_value"] == "live-pay" and not pay["redacted"]

    people_grant.delete()
    grant_operation(operator, "hr.view_people", "self")
    check_hidden()
    grant_operation(operator, "hr.view_people")
    salary_grant.delete()
    check_hidden()
    grant_operation(operator, "hr.view_person_salary", "self")
    check_hidden(refresh=True)
    grant_operation(operator, "hr.view_person_salary")
    reservation.ownership_review = {"reasons": ["multiple_owners"]}
    reservation.save(update_fields=["ownership_review"])
    check_hidden()
    assert candidate.formal_source.snapshot["source_salary"] == "candidate-pay"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "field,value",
    [("name", "更新姓名"), ("recruitment_number", "REC-NEW"), ("recruitment_number", None)],
)
def test_live_candidate_identity_change_keeps_public_fields_and_withholds_salary(
    salary_candidate, monkeypatch, field, value
):
    actor, operator, candidate, employee = salary_candidate
    register_salary_candidate(candidate, employee)
    grant_operation(operator, "hr.view_people")
    grant_operation(operator, "hr.view_person_salary")
    monkeypatch.setattr(
        queries.integration_services,
        "read_candidate_source",
        lambda *args: live_candidate(candidate, school="实时学校", **{field: value}),
    )
    detail = services.candidate_detail(actor, candidate.pk, refresh_source=True)
    assert detail["source_read"]["state"] == "live"
    assert detail["source"][field] == value and detail["source"]["school"] == "实时学校"
    assert_salary_hidden(detail)


@pytest.mark.django_db
def test_live_candidate_salary_ignores_unverified_retained_values(salary_candidate, monkeypatch):
    actor, operator, candidate, employee = salary_candidate
    register_salary_candidate(candidate, employee)
    grant_operation(operator, "hr.view_people")
    grant_operation(operator, "hr.view_person_salary")
    candidate.details["source_salary"] = "unverified-local-pay"
    candidate.details["source_profile"].update(
        recruitment_number="other-recruitment", source_salary="unverified-retained-pay"
    )
    candidate.save(update_fields=["details"])
    monkeypatch.setattr(
        queries.integration_services,
        "read_candidate_source",
        lambda *args: live_candidate(candidate, source_salary=None),
    )
    detail = services.candidate_detail(actor, candidate.pk, refresh_source=True)
    assert detail["source"]["source_intern_salary_check"] == "candidate-check"
    field = next(
        f for g in detail["detail_groups"] for f in g["fields"] if f["key"] == "source_salary"
    )
    assert field["value"] is None and field["source_value"] is None
    assert "unverified-local-pay" not in repr(detail)
    assert "unverified-retained-pay" not in repr(detail)


@pytest.mark.django_db
def test_live_candidate_rechecks_expiring_salary_grant_in_http_get(
    salary_candidate, client, monkeypatch
):
    actor, operator, candidate, employee = salary_candidate
    register_salary_candidate(candidate, employee)
    grant_operation(operator, "hr.view_people")
    expires = timezone.now() + timedelta(minutes=5)
    grant_operation(operator, "hr.view_person_salary", valid_until=expires)
    login(client, actor)
    url = f"/api/v1/hr/candidates/{candidate.pk}"
    assert client.get(url).json()["source"]["source_salary"] == "candidate-pay"

    def read(*args):
        monkeypatch.setattr(timezone, "now", lambda: expires + timedelta(seconds=1))
        return live_candidate(candidate, school="实时学校")

    monkeypatch.setattr(queries.integration_services, "read_candidate_source", read)
    response = client.get(url, {"refresh_source": "true"})
    assert response.status_code == 200
    assert response.json()["source"]["school"] == "实时学校"
    assert_salary_hidden(response.json())


@pytest.mark.django_db
def test_live_candidate_requires_continuous_registration_and_source(salary_candidate, monkeypatch):
    actor, operator, candidate, employee = salary_candidate
    grant_operation(operator, "hr.view_people")
    grant_operation(operator, "hr.view_person_salary")

    def register_during_read(*args):
        register_salary_candidate(candidate, employee)
        return live_candidate(candidate)

    monkeypatch.setattr(queries.integration_services, "read_candidate_source", register_during_read)
    assert_salary_hidden(services.candidate_detail(actor, candidate.pk, refresh_source=True))
    cached = services.candidate_detail(actor, candidate.pk)
    assert cached["source"]["source_salary"] == "candidate-pay"

    def rebind_person_during_read(*args):
        other = Person.objects.create(name=employee.name, employee_no="MCE00001235")
        reservation = CandidateNumberReservation.objects.get(person=employee)
        reservation.person, reservation.employee_no, reservation.sequence = (
            other,
            other.employee_no,
            1235,
        )
        reservation.save(update_fields=["person", "employee_no", "sequence"])
        receipt = OnboardingMaterialReceipt.objects.get(candidate=candidate)
        receipt.bound_person = other
        receipt.save(update_fields=["bound_person"])
        case = receipt.onboarding
        case.person = other
        case.details["employee_no"] = other.employee_no
        case.details["formal_registration"]["person_id"] = other.pk
        case.save(update_fields=["person", "details"])
        candidate.details.update(employee_no=other.employee_no, person_id=other.pk)
        candidate.save(update_fields=["details"])
        return live_candidate(candidate)

    monkeypatch.setattr(
        queries.integration_services, "read_candidate_source", rebind_person_during_read
    )
    assert_salary_hidden(services.candidate_detail(actor, candidate.pk, refresh_source=True))
    assert (
        services.candidate_detail(actor, candidate.pk)["source"]["source_salary"] == "candidate-pay"
    )

    def move_source_during_read(*args):
        CandidateSourceRecord.objects.filter(pk=candidate.formal_source.pk).update(
            record_id="other-source-row"
        )
        return live_candidate(candidate)

    monkeypatch.setattr(
        queries.integration_services, "read_candidate_source", move_source_during_read
    )
    with pytest.raises(PermissionDenied):
        services.candidate_detail(actor, candidate.pk, refresh_source=True)


@pytest.mark.django_db
def test_legacy_candidate_salary_retains_its_django_permission(django_user_model):
    from django.contrib.auth.models import Permission

    actor = user_with(
        django_user_model,
        "legacy-candidate-pay",
        "view_candidate",
        "manage_candidate_training_scope",
    )
    submit("legacy-pay", source_salary="legacy-source-pay")
    candidate = Candidate.objects.get()
    assert "source_salary" not in services.candidate_detail(actor, candidate.pk)["source"]
    actor.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="payroll", codename="view_current_position_costs"
        )
    )
    actor = django_user_model.objects.get(pk=actor.pk)
    assert (
        services.candidate_detail(actor, candidate.pk)["source"]["source_salary"]
        == "legacy-source-pay"
    )


@pytest.mark.django_db
def test_onboarding_summary_reads_the_existing_case(django_user_model, monkeypatch):
    actor = user_with(
        django_user_model,
        "profile-onboarding",
        "view_candidate",
        "change_candidate",
        "manage_candidate_training_scope",
        "view_pendingonboarding",
        "add_pendingonboarding",
    )
    initialize()
    monkeypatch.setattr(
        integration_services, "active_candidate_number_scope_digest", lambda: "b" * 64
    )
    submit("onboarding-profile", number_status="ready")
    candidate = Candidate.objects.get()
    services.record_local_training_pass(actor, candidate.pk, day=1)
    services.record_local_training_pass(actor, candidate.pk, day=2)
    detail = services.candidate_detail(actor, candidate.pk)
    assert detail["has_onboarding"]
    group = next(group for group in detail["detail_groups"] if group["key"] == "onboarding")
    fields = {field["key"]: field["value"] for field in group["fields"]}
    assert fields["onboarding_status"] == "办理中"
    assert fields["onboarding_summary"]["account"] == "pending"
    assert fields["onboarding_summary"]["registration"] is False
    assert fields["person_link"] is None


@pytest.mark.django_db
def test_detail_groups_use_natural_business_labels_without_mechanical_source_prefix(
    django_user_model,
):
    actor = user_with(
        django_user_model,
        "profile-natural-labels",
        "view_candidate",
        "manage_candidate_training_scope",
    )
    submit("natural-labels-profile")
    candidate = Candidate.objects.get()

    detail = services.candidate_detail(actor, candidate.pk)
    source_fields = [
        field
        for group in detail["detail_groups"]
        for field in group["fields"]
        if field.get("source_field")
    ]
    labels = {field["key"]: field["label"] for field in source_fields}

    assert labels["source"] == "招聘渠道"
    assert labels["source_phone_check"] == "手机号判断"
    assert labels["source_project_joined"] == "是否已入项"
    assert labels["source_security_level"] == "密级"
    assert labels["source_reminder"] == "提醒按钮"
    assert labels["source_offer_action"] == "进入offer审批"
    assert labels["source_message_status"] == "消息推送"
    assert labels["source_created_date"] == "创建记录日期"
    assert labels["source_created_at"] == "创建时间"
    assert labels["source_subsidy_days"] == "培训补贴发放天数（项目经理填写）"
    assert labels["source_checkout_status"] == "第一天签退情况"
    assert labels["source_checkin_account"] == "个人账号-签到"
    assert labels["source_employment_status"] == "在职状态"
    assert labels["source_salary"] == "薪资"
    assert labels["source_hire_date"] == "入职日期"
    assert labels["source_ad_account"] == "AD账号"
    assert labels["source_workstation"] == "工位"
    assert labels["source_status"] == "状态"
    assert labels["source_onboarding_status"] == "进入入职清单"
    assert labels["source_person_link"] == "人员"
    assert [
        field["key"] for field in source_fields if field["label"].startswith(("来源", "飞书原表-"))
    ] == []
