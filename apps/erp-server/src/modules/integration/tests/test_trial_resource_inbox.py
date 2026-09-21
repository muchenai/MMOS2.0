import copy
import json
from datetime import timedelta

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


def test_processing_routes_recommendation_result_and_completes_inbox():
    _pmo, pm, _project, trial = _approved_trial()
    from modules.annotation.models import TrialRecommendationRequest
    from modules.integration import services

    request = TrialRecommendationRequest.objects.create(
        trial=trial,
        pool="IDLE",
        status="RUNNING",
        dispatch_status="SENT",
        requested_by_id=int(pm.session["_auth_user_id"]),
        idempotency_key="process-rec",
        request_hash="r" * 64,
        external_provider="talent-test",
        external_request_id="EXT-PROCESS-REC",
    )
    event = services.ingest_verified_trial_resource_event(
        _recommendation_event(
            event_key="evt-process-rec",
            external_request_id="EXT-PROCESS-REC",
            normalized_payload={
                "status": "FAILED",
                "error_code": "NO_MATCH",
                "candidates": [],
            },
        )
    )

    result = services.process_trial_resource_inbox_event(event["inbox_id"])

    request.refresh_from_db()
    inbox = IntegrationInboxEvent.objects.get(pk=event["inbox_id"])
    assert result["status"] == "PROCESSED"
    assert request.status == "FAILED"
    assert inbox.status == "PROCESSED"
    assert inbox.attempt_count == 1
    assert inbox.processed_at is not None


def test_processing_routes_approved_secondment_and_creates_unique_trial_member():
    _pmo, pm, project, trial = _approved_trial()
    user_id = int(pm.session["_auth_user_id"])
    from modules.annotation.models import (
        ProjectMember,
        TrialRecommendationRequest,
        TrialResourceCandidate,
        TrialSecondmentRequest,
    )
    from modules.hr.models import Person
    from modules.integration import services

    person = Person.objects.create(
        employee_no="PROCESS-SEC-1",
        name="处理借调人员",
        status="ACTIVE",
        person_type="INTERNAL",
    )
    recommendation = TrialRecommendationRequest.objects.create(
        trial=trial,
        pool="IDLE",
        status="SUCCEEDED",
        requested_by_id=user_id,
        idempotency_key="process-sec-source",
        request_hash="s" * 64,
    )
    candidate = TrialResourceCandidate.objects.create(
        recommendation_request=recommendation,
        person=person,
        source_pool="IDLE",
        stable_subject_key=f"person:{person.pk}",
        display_name_snapshot=person.name,
        employee_no_snapshot=person.employee_no,
    )
    secondment = TrialSecondmentRequest.objects.create(
        trial=trial,
        candidate=candidate,
        person=person,
        requested_by_id=user_id,
        idempotency_key="process-sec",
        request_hash="t" * 64,
        status="PENDING",
        dispatch_status="SENT",
        external_provider="talent-test",
        external_request_id="EXT-PROCESS-SEC",
    )
    event = services.ingest_verified_trial_resource_event(
        {
            "provider": "talent-test",
            "event_key": "evt-process-sec",
            "resource_kind": "secondment",
            "external_request_id": "EXT-PROCESS-SEC",
            "event_version": 1,
            "occurred_at": "2026-09-21T08:01:00Z",
            "normalized_payload": {"status": "APPROVED", "reason": "同意借调"},
        }
    )

    services.process_trial_resource_inbox_event(event["inbox_id"])

    secondment.refresh_from_db()
    inbox = IntegrationInboxEvent.objects.get(pk=event["inbox_id"])
    assert secondment.status == "APPROVED"
    assert (
        ProjectMember.objects.filter(
            project=project,
            person=person,
            project_role="TRIAL_PARTICIPANT",
        ).count()
        == 1
    )
    assert inbox.status == "PROCESSED"
    assert inbox.attempt_count == 1


def test_processing_routes_recruitment_without_direct_project_membership():
    _pmo, pm, project, trial = _approved_trial()
    from modules.annotation.models import ProjectMember
    from modules.hr.models import Person, RecruitmentDemand, RecruitmentDemandPerson
    from modules.integration import services

    demand = RecruitmentDemand.objects.create(
        demand_type=RecruitmentDemand.DemandType.TRIAL,
        project=project,
        trial=trial,
        initiation_application=project.initiation,
        requested_by_id=int(pm.session["_auth_user_id"]),
        headcount=1,
        requirement_text="内部试标人员",
        status="DRAFT",
        dispatch_status="SENT",
        idempotency_key="process-hire",
        request_hash="h" * 64,
        external_provider="talent-test",
        external_request_id="EXT-PROCESS-HIRE",
    )
    person = Person.objects.create(
        employee_no="PROCESS-HIRE-1",
        name="处理招聘人员",
        status="ACTIVE",
        person_type="INTERNAL",
    )
    event = services.ingest_verified_trial_resource_event(
        {
            "provider": "talent-test",
            "event_key": "evt-process-hire",
            "resource_kind": "recruitment",
            "external_request_id": "EXT-PROCESS-HIRE",
            "event_version": 1,
            "occurred_at": "2026-09-21T08:02:00Z",
            "normalized_payload": {"person_id": person.pk},
        }
    )

    services.process_trial_resource_inbox_event(event["inbox_id"])

    inbox = IntegrationInboxEvent.objects.get(pk=event["inbox_id"])
    assert RecruitmentDemandPerson.objects.filter(demand=demand, person=person).count() == 1
    assert ProjectMember.objects.filter(project=project, person=person).count() == 0
    assert inbox.status == "PROCESSED"


def test_processing_ignores_stale_event_and_conflicts_on_same_processed_version():
    _pmo, pm, _project, trial = _approved_trial()
    from modules.annotation.models import TrialRecommendationRequest
    from modules.integration import services
    from modules.integration.models import IntegrationSyncFailure

    request = TrialRecommendationRequest.objects.create(
        trial=trial,
        pool="IDLE",
        status="RUNNING",
        dispatch_status="SENT",
        requested_by_id=int(pm.session["_auth_user_id"]),
        idempotency_key="ordering-rec",
        request_hash="o" * 64,
        external_provider="talent-test",
        external_request_id="EXT-ORDERING-REC",
    )
    version_two = services.ingest_verified_trial_resource_event(
        _recommendation_event(
            event_key="evt-ordering-v2",
            external_request_id="EXT-ORDERING-REC",
            event_version=2,
            normalized_payload={
                "status": "FAILED",
                "error_code": "NO_MATCH",
                "candidates": [],
            },
        )
    )
    services.process_trial_resource_inbox_event(version_two["inbox_id"])
    version_one = services.ingest_verified_trial_resource_event(
        _recommendation_event(
            event_key="evt-ordering-v1",
            external_request_id="EXT-ORDERING-REC",
            event_version=1,
            normalized_payload={
                "status": "FAILED",
                "error_code": "OLDER_RESULT",
                "candidates": [],
            },
        )
    )
    services.process_trial_resource_inbox_event(version_one["inbox_id"])
    same_version = services.ingest_verified_trial_resource_event(
        _recommendation_event(
            event_key="evt-ordering-v2-conflict",
            external_request_id="EXT-ORDERING-REC",
            event_version=2,
            normalized_payload={
                "status": "FAILED",
                "error_code": "CONFLICTING_RESULT",
                "candidates": [],
            },
        )
    )
    services.process_trial_resource_inbox_event(same_version["inbox_id"])

    request.refresh_from_db()
    stale = IntegrationInboxEvent.objects.get(pk=version_one["inbox_id"])
    conflict = IntegrationInboxEvent.objects.get(pk=same_version["inbox_id"])
    failure = IntegrationSyncFailure.objects.get(status="CONFLICT")
    assert request.error_code == "NO_MATCH"
    assert stale.status == "IGNORED_STALE"
    assert conflict.status == "CONFLICT"
    assert conflict.error_code == "EVENT_VERSION_CONFLICT"
    assert "CONFLICTING_RESULT" not in json.dumps(failure.details)


def test_processing_unknown_request_is_a_deterministic_failure():
    from modules.integration import services

    event = services.ingest_verified_trial_resource_event(
        _recommendation_event(
            event_key="evt-unknown-request",
            external_request_id="EXT-UNKNOWN",
        )
    )

    result = services.process_trial_resource_inbox_event(event["inbox_id"])

    inbox = IntegrationInboxEvent.objects.get(pk=event["inbox_id"])
    assert result["status"] == "FAILED"
    assert inbox.status == "FAILED"
    assert inbox.error_code == "UNKNOWN_EXTERNAL_REQUEST"


def test_processing_business_validation_error_is_a_deterministic_failure():
    _pmo, pm, _project, trial = _approved_trial()
    from modules.annotation.models import TrialRecommendationRequest
    from modules.integration import services

    TrialRecommendationRequest.objects.create(
        trial=trial,
        pool="IDLE",
        status="RUNNING",
        dispatch_status="SENT",
        requested_by_id=int(pm.session["_auth_user_id"]),
        idempotency_key="invalid-payload-rec",
        request_hash="v" * 64,
        external_provider="talent-test",
        external_request_id="EXT-INVALID-PAYLOAD",
    )
    event = services.ingest_verified_trial_resource_event(
        _recommendation_event(
            event_key="evt-invalid-business-payload",
            external_request_id="EXT-INVALID-PAYLOAD",
            normalized_payload={"status": "FAILED", "error_code": "", "candidates": []},
        )
    )

    services.process_trial_resource_inbox_event(event["inbox_id"])

    inbox = IntegrationInboxEvent.objects.get(pk=event["inbox_id"])
    assert inbox.status == "FAILED"
    assert inbox.error_code == "BUSINESS_STATE_REJECTED"


def test_processing_result_for_ended_trial_is_a_deterministic_failure():
    _pmo, pm, project, trial = _approved_trial()
    from modules.annotation.models import TrialRecommendationRequest
    from modules.integration import services

    TrialRecommendationRequest.objects.create(
        trial=trial,
        pool="IDLE",
        status="RUNNING",
        dispatch_status="SENT",
        requested_by_id=int(pm.session["_auth_user_id"]),
        idempotency_key="ended-trial-rec",
        request_hash="e" * 64,
        external_provider="talent-test",
        external_request_id="EXT-ENDED-TRIAL",
    )
    project.status = "OPERATING"
    project.save(update_fields=["status", "updated_at"])
    event = services.ingest_verified_trial_resource_event(
        _recommendation_event(
            event_key="evt-ended-trial",
            external_request_id="EXT-ENDED-TRIAL",
            normalized_payload={
                "status": "FAILED",
                "error_code": "LATE_RESULT",
                "candidates": [],
            },
        )
    )

    services.process_trial_resource_inbox_event(event["inbox_id"])

    inbox = IntegrationInboxEvent.objects.get(pk=event["inbox_id"])
    assert inbox.status == "FAILED"
    assert inbox.error_code == "BUSINESS_STATE_REJECTED"


def test_processing_recruitment_with_unknown_person_is_a_deterministic_failure():
    _pmo, pm, project, trial = _approved_trial()
    from modules.hr.models import RecruitmentDemand
    from modules.integration import services

    RecruitmentDemand.objects.create(
        demand_type=RecruitmentDemand.DemandType.TRIAL,
        project=project,
        trial=trial,
        initiation_application=project.initiation,
        requested_by_id=int(pm.session["_auth_user_id"]),
        headcount=1,
        requirement_text="内部试标人员",
        status="DRAFT",
        dispatch_status="SENT",
        idempotency_key="unknown-person-hire",
        request_hash="u" * 64,
        external_provider="talent-test",
        external_request_id="EXT-UNKNOWN-PERSON",
    )
    event = services.ingest_verified_trial_resource_event(
        {
            "provider": "talent-test",
            "event_key": "evt-unknown-person",
            "resource_kind": "recruitment",
            "external_request_id": "EXT-UNKNOWN-PERSON",
            "event_version": 1,
            "occurred_at": "2026-09-21T08:03:00Z",
            "normalized_payload": {"person_id": 999999},
        }
    )

    services.process_trial_resource_inbox_event(event["inbox_id"])

    inbox = IntegrationInboxEvent.objects.get(pk=event["inbox_id"])
    assert inbox.status == "FAILED"
    assert inbox.error_code == "BUSINESS_STATE_REJECTED"


def test_new_inbox_is_enqueued_once_after_commit(mocker, django_capture_on_commit_callbacks):
    from modules.integration import services

    delay = mocker.patch("modules.integration.tasks.process_trial_resource_inbox_event_task.delay")
    event = _recommendation_event(event_key="evt-enqueue-once")
    with django_capture_on_commit_callbacks(execute=True):
        first = services.ingest_verified_trial_resource_event(event)
    with django_capture_on_commit_callbacks(execute=True):
        second = services.ingest_verified_trial_resource_event(copy.deepcopy(event))

    delay.assert_called_once_with(first["inbox_id"])
    assert second["duplicate"] is True


def test_inbox_broker_failure_keeps_event_received(mocker, django_capture_on_commit_callbacks):
    from modules.integration import services

    mocker.patch(
        "modules.integration.tasks.process_trial_resource_inbox_event_task.delay",
        side_effect=RuntimeError("broker URL with credentials must not be logged"),
    )
    with django_capture_on_commit_callbacks(execute=True):
        result = services.ingest_verified_trial_resource_event(
            _recommendation_event(event_key="evt-broker-failure")
        )

    inbox = IntegrationInboxEvent.objects.get(pk=result["inbox_id"])
    assert inbox.status == "RECEIVED"
    assert inbox.attempt_count == 0


def test_inbox_processing_task_stops_after_three_retries_and_marks_exhausted(mocker):
    inbox = _inbox("talent-test", "evt-retry-exhausted")
    from modules.integration.tasks import process_trial_resource_inbox_event_task
    from modules.integration.use_cases.trial_resource_processing import (
        RetryableInboxProcessingError,
    )

    process = mocker.patch(
        "modules.integration.services.process_trial_resource_inbox_event",
        side_effect=RetryableInboxProcessingError("TRANSIENT_INTERNAL"),
    )

    result = process_trial_resource_inbox_event_task.apply(args=(inbox.pk,))

    inbox.refresh_from_db()
    assert result.failed()
    assert process.call_count == 4
    assert inbox.status == "FAILED"
    assert inbox.error_code == "RETRY_EXHAUSTED"


def test_recovery_only_enqueues_stale_received_and_processing_events(
    mocker, django_capture_on_commit_callbacks
):
    from modules.integration import services

    old = timezone.now() - timedelta(minutes=10)
    rows = {}
    for status in (
        "RECEIVED",
        "PROCESSING",
        "FAILED",
        "CONFLICT",
        "IGNORED_STALE",
        "PROCESSED",
    ):
        row = _inbox("talent-test", f"evt-recovery-{status.lower()}")
        IntegrationInboxEvent.objects.filter(pk=row.pk).update(status=status, updated_at=old)
        rows[status] = row
    delay = mocker.patch("modules.integration.tasks.process_trial_resource_inbox_event_task.delay")

    with django_capture_on_commit_callbacks(execute=True):
        recovered = services.recover_trial_resource_inbox_events(
            stale_seconds=300,
            limit=100,
        )

    assert recovered == 2
    assert set(call.args[0] for call in delay.call_args_list) == {
        rows["RECEIVED"].pk,
        rows["PROCESSING"].pk,
    }
    rows["RECEIVED"].refresh_from_db()
    rows["PROCESSING"].refresh_from_db()
    assert rows["RECEIVED"].status == "RECEIVED"
    assert rows["PROCESSING"].status == "RECEIVED"
