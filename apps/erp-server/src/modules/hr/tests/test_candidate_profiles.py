import json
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
from modules.hr.models import Candidate, CandidateSourceRecord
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


@pytest.mark.django_db
def test_http_detail_and_attachment_check_independent_permissions(client, settings, monkeypatch):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="candidate-profile-http")
    grant_operation(person, "hr.view_onboarding_candidates")
    grant_operation(person, "hr.manage_onboarding_candidate_scope")
    submit("http-profile", school="HTTP验证学校")
    candidate = Candidate.objects.get()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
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
    response = client.get(url, {"refresh_source": "true"})
    assert response.status_code == 200
    assert response.json()["source"]["school"] == "HTTP验证学校"
    assert response.json()["source_read"]["state"] == "live"
    assert response["Cache-Control"] == "private, no-store"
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
