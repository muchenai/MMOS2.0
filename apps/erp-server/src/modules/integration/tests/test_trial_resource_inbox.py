import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone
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
