import copy
import json

import pytest
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError
from tests.test_project_trials import _approved_trial

from modules.integration.models import IntegrationInboxEvent

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def settings_override(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def _inbox(provider: str, event_key: str) -> IntegrationInboxEvent:
    return IntegrationInboxEvent.objects.create(
        provider=provider,
        event_key=event_key,
        resource_kind="recommendation",
        external_request_id="EXT-1",
        correlation_key="recommendation:EXT-1",
        event_version=1,
        payload_hash="a" * 64,
        verified_at=timezone.now(),
        status="RECEIVED",
        details={"status": "SUCCEEDED", "candidates": []},
    )


def _recommendation_event(**overrides):
    event = {
        "provider": "talent-test",
        "event_key": "evt-rec-1",
        "resource_kind": "recommendation",
        "external_request_id": "EXT-REC-1",
        "event_version": 1,
        "occurred_at": "2026-09-21T08:00:00Z",
        "normalized_payload": {
            "status": "SUCCEEDED",
            "error_code": "",
            "candidates": [],
        },
    }
    event.update(overrides)
    return event


def test_event_key_is_namespaced_by_provider():
    first = _inbox("talent-a", "evt-1")
    second = _inbox("talent-b", "evt-1")

    assert first.pk != second.pk
    with pytest.raises(IntegrityError), transaction.atomic():
        _inbox("talent-a", "evt-1")


def test_external_request_ids_are_namespaced_by_provider():
    _pmo, pm, project, trial = _approved_trial()
    user_id = int(pm.session["_auth_user_id"])

    from modules.annotation.models import (
        TrialRecommendationRequest,
        TrialResourceCandidate,
        TrialSecondmentRequest,
    )
    from modules.hr.models import Person, RecruitmentDemand

    recommendation_a = TrialRecommendationRequest.objects.create(
        trial=trial,
        pool="IDLE",
        status="RUNNING",
        requested_by_id=user_id,
        idempotency_key="provider-rec-a",
        request_hash="a" * 64,
        external_provider="talent-a",
        external_request_id="EXT-SHARED",
    )
    recommendation_b = TrialRecommendationRequest.objects.create(
        trial=trial,
        pool="IDLE",
        status="RUNNING",
        requested_by_id=user_id,
        idempotency_key="provider-rec-b",
        request_hash="b" * 64,
        external_provider="talent-b",
        external_request_id="EXT-SHARED",
    )
    assert recommendation_a.pk != recommendation_b.pk
    with pytest.raises(IntegrityError), transaction.atomic():
        TrialRecommendationRequest.objects.create(
            trial=trial,
            pool="IDLE",
            status="RUNNING",
            requested_by_id=user_id,
            idempotency_key="provider-rec-duplicate",
            request_hash="c" * 64,
            external_provider="talent-a",
            external_request_id="EXT-SHARED",
        )

    people = [
        Person.objects.create(employee_no=f"PROVIDER-{index}", name=f"人员{index}")
        for index in range(1, 4)
    ]
    candidates = [
        TrialResourceCandidate.objects.create(
            recommendation_request=recommendation_a,
            person=person,
            source_pool="IDLE",
            stable_subject_key=f"person:{person.pk}",
            display_name_snapshot=person.name,
            employee_no_snapshot=person.employee_no,
        )
        for person in people
    ]
    secondment_a = TrialSecondmentRequest.objects.create(
        trial=trial,
        candidate=candidates[0],
        person=people[0],
        requested_by_id=user_id,
        idempotency_key="provider-sec-a",
        request_hash="d" * 64,
        external_provider="talent-a",
        external_request_id="SEC-SHARED",
    )
    secondment_b = TrialSecondmentRequest.objects.create(
        trial=trial,
        candidate=candidates[1],
        person=people[1],
        requested_by_id=user_id,
        idempotency_key="provider-sec-b",
        request_hash="e" * 64,
        external_provider="talent-b",
        external_request_id="SEC-SHARED",
    )
    assert secondment_a.pk != secondment_b.pk
    with pytest.raises(IntegrityError), transaction.atomic():
        TrialSecondmentRequest.objects.create(
            trial=trial,
            candidate=candidates[2],
            person=people[2],
            requested_by_id=user_id,
            idempotency_key="provider-sec-duplicate",
            request_hash="f" * 64,
            external_provider="talent-a",
            external_request_id="SEC-SHARED",
        )

    common_demand = {
        "demand_type": RecruitmentDemand.DemandType.TRIAL,
        "project": project,
        "trial": trial,
        "initiation_application": project.initiation,
        "requested_by_id": user_id,
        "headcount": 1,
        "requirement_text": "内部试标人员",
        "status": "PENDING",
        "dispatch_status": RecruitmentDemand.DispatchStatus.SENT,
    }
    recruitment_a = RecruitmentDemand.objects.create(
        **common_demand,
        idempotency_key="provider-hire-a",
        request_hash="1" * 64,
        external_provider="talent-a",
        external_request_id="HIRE-SHARED",
    )
    recruitment_b = RecruitmentDemand.objects.create(
        **common_demand,
        idempotency_key="provider-hire-b",
        request_hash="2" * 64,
        external_provider="talent-b",
        external_request_id="HIRE-SHARED",
    )
    assert recruitment_a.pk != recruitment_b.pk
    with pytest.raises(IntegrityError), transaction.atomic():
        RecruitmentDemand.objects.create(
            **common_demand,
            idempotency_key="provider-hire-duplicate",
            request_hash="3" * 64,
            external_provider="talent-a",
            external_request_id="HIRE-SHARED",
        )


def test_blank_external_namespace_remains_compatible_with_existing_rows():
    _pmo, pm, _project, trial = _approved_trial()
    user_id = int(pm.session["_auth_user_id"])
    from modules.annotation.models import TrialRecommendationRequest

    for index in range(2):
        TrialRecommendationRequest.objects.create(
            trial=trial,
            pool="IDLE",
            status="NOT_CONFIGURED",
            requested_by_id=user_id,
            idempotency_key=f"blank-provider-{index}",
            request_hash=str(index) * 64,
            external_provider="",
            external_request_id="",
        )

    assert TrialRecommendationRequest.objects.filter(external_provider="").count() == 2


def test_verified_event_ingest_is_idempotent_and_provider_scoped():
    from modules.integration import services

    event = _recommendation_event()
    first = services.ingest_verified_trial_resource_event(event)
    second = services.ingest_verified_trial_resource_event(copy.deepcopy(event))
    other_provider = services.ingest_verified_trial_resource_event(
        _recommendation_event(provider="talent-other")
    )

    assert first == {
        "inbox_id": first["inbox_id"],
        "status": "RECEIVED",
        "duplicate": False,
        "conflict": False,
    }
    assert second == {
        "inbox_id": first["inbox_id"],
        "status": "RECEIVED",
        "duplicate": True,
        "conflict": False,
    }
    assert other_provider["inbox_id"] != first["inbox_id"]
    assert IntegrationInboxEvent.objects.count() == 2


def test_same_event_key_with_changed_payload_is_recorded_as_conflict_without_overwrite():
    from modules.integration import services
    from modules.integration.models import IntegrationSyncFailure

    event = _recommendation_event()
    first = services.ingest_verified_trial_resource_event(event)
    original = IntegrationInboxEvent.objects.get(pk=first["inbox_id"])
    original_hash = original.payload_hash
    original_details = copy.deepcopy(original.details)
    changed = copy.deepcopy(event)
    changed["normalized_payload"] = {
        "status": "FAILED",
        "error_code": "UPSTREAM-SENSITIVE-MESSAGE",
        "candidates": [],
    }

    conflict = services.ingest_verified_trial_resource_event(changed)

    original.refresh_from_db()
    failure = IntegrationSyncFailure.objects.get()
    assert conflict == {
        "inbox_id": original.pk,
        "status": "CONFLICT",
        "duplicate": False,
        "conflict": True,
    }
    assert original.payload_hash == original_hash
    assert original.details == original_details
    assert failure.status == "CONFLICT"
    assert "UPSTREAM-SENSITIVE-MESSAGE" not in json.dumps(failure.details)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda event: event["normalized_payload"].update(token="secret-token"),
        lambda event: event.update(verified_at="2026-09-21T08:00:01Z"),
    ],
)
def test_verified_event_rejects_unknown_or_sensitive_fields_without_writing(mutation):
    from modules.integration import services

    event = _recommendation_event()
    mutation(event)

    with pytest.raises(HttpError) as exc_info:
        services.ingest_verified_trial_resource_event(event)

    assert exc_info.value.status_code == 422
    assert IntegrationInboxEvent.objects.count() == 0


def test_external_recommendation_result_uses_provider_and_request_id():
    _pmo, pm, _project, trial = _approved_trial()
    user_id = int(pm.session["_auth_user_id"])
    from modules.annotation import services
    from modules.annotation.models import TrialRecommendationRequest

    rows = []
    for provider in ("talent-a", "talent-b"):
        rows.append(
            TrialRecommendationRequest.objects.create(
                trial=trial,
                pool="IDLE",
                status="RUNNING",
                dispatch_status="SENT",
                requested_by_id=user_id,
                idempotency_key=f"external-rec-{provider}",
                request_hash=provider.ljust(64, "x"),
                external_provider=provider,
                external_request_id="EXT-REC-SHARED",
            )
        )

    services.apply_external_recommendation_result(
        "talent-b",
        "EXT-REC-SHARED",
        "talent-b:evt-rec-result",
        {"status": "FAILED", "error_code": "NO_MATCH", "candidates": []},
    )

    for row in rows:
        row.refresh_from_db()
    assert rows[0].status == "RUNNING"
    assert rows[1].status == "FAILED"


def test_external_secondment_result_uses_provider_and_request_id():
    _pmo, pm, _project, trial = _approved_trial()
    user_id = int(pm.session["_auth_user_id"])
    from modules.annotation import services
    from modules.annotation.models import (
        TrialRecommendationRequest,
        TrialResourceCandidate,
        TrialSecondmentRequest,
    )
    from modules.hr.models import Person

    recommendation = TrialRecommendationRequest.objects.create(
        trial=trial,
        pool="IDLE",
        status="SUCCEEDED",
        requested_by_id=user_id,
        idempotency_key="external-sec-source",
        request_hash="s" * 64,
    )
    rows = []
    for index, provider in enumerate(("talent-a", "talent-b"), start=1):
        person = Person.objects.create(
            employee_no=f"EXT-SEC-{index}",
            name=f"借调人员{index}",
        )
        candidate = TrialResourceCandidate.objects.create(
            recommendation_request=recommendation,
            person=person,
            source_pool="IDLE",
            stable_subject_key=f"person:{person.pk}",
            display_name_snapshot=person.name,
            employee_no_snapshot=person.employee_no,
        )
        rows.append(
            TrialSecondmentRequest.objects.create(
                trial=trial,
                candidate=candidate,
                person=person,
                requested_by_id=user_id,
                idempotency_key=f"external-sec-{provider}",
                request_hash=provider.ljust(64, "y"),
                status="PENDING",
                dispatch_status="SENT",
                external_provider=provider,
                external_request_id="EXT-SEC-SHARED",
            )
        )

    services.apply_external_secondment_result(
        "talent-b",
        "EXT-SEC-SHARED",
        "talent-b:evt-sec-result",
        {"status": "REJECTED", "reason": "资源暂不可用"},
    )

    for row in rows:
        row.refresh_from_db()
    assert rows[0].status == "PENDING"
    assert rows[1].status == "REJECTED"


def test_external_recruitment_result_requires_master_person_and_does_not_join_project():
    _pmo, pm, project, trial = _approved_trial()
    user_id = int(pm.session["_auth_user_id"])
    from modules.annotation.models import ProjectMember
    from modules.hr import services
    from modules.hr.models import Person, RecruitmentDemand, RecruitmentDemandPerson

    common = {
        "demand_type": RecruitmentDemand.DemandType.TRIAL,
        "project": project,
        "trial": trial,
        "initiation_application": project.initiation,
        "requested_by_id": user_id,
        "headcount": 1,
        "requirement_text": "内部试标人员",
        "status": "DRAFT",
        "dispatch_status": RecruitmentDemand.DispatchStatus.SENT,
        "external_request_id": "EXT-HIRE-SHARED",
    }
    rows = [
        RecruitmentDemand.objects.create(
            **common,
            idempotency_key=f"external-hire-{provider}",
            request_hash=provider.ljust(64, "z"),
            external_provider=provider,
        )
        for provider in ("talent-a", "talent-b")
    ]
    person = Person.objects.create(
        employee_no="EXT-HIRE-PERSON-1",
        name="招聘到位人员",
        status="ACTIVE",
        person_type="INTERNAL",
    )

    services.confirm_external_trial_recruitment_person(
        "talent-b",
        "EXT-HIRE-SHARED",
        "talent-b:evt-hire-result",
        {"person_id": person.pk},
    )

    assert RecruitmentDemandPerson.objects.filter(demand=rows[1], person=person).count() == 1
    assert RecruitmentDemandPerson.objects.filter(demand=rows[0], person=person).count() == 0
    assert ProjectMember.objects.filter(project=project, person=person).count() == 0
    with pytest.raises(HttpError) as extra_field_error:
        services.confirm_external_trial_recruitment_person(
            "talent-b",
            "EXT-HIRE-SHARED",
            "talent-b:evt-hire-name",
            {"person_id": person.pk, "name": "禁止姓名匹配"},
        )
    assert extra_field_error.value.status_code == 422


def test_external_result_services_return_404_for_unknown_namespace():
    from modules.annotation import services as annotation_services
    from modules.hr import services as hr_services

    calls = [
        lambda: annotation_services.apply_external_recommendation_result(
            "unknown", "missing", "unknown:rec", {"status": "FAILED"}
        ),
        lambda: annotation_services.apply_external_secondment_result(
            "unknown", "missing", "unknown:sec", {"status": "REJECTED"}
        ),
        lambda: hr_services.confirm_external_trial_recruitment_person(
            "unknown", "missing", "unknown:hire", {"person_id": 1}
        ),
    ]
    for call in calls:
        with pytest.raises(Http404):
            call()
