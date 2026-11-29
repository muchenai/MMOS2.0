from datetime import date

import pytest
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.approval import services as approval
from modules.hr.models import (
    Candidate,
    OnboardingAnomaly,
    OnboardingAnomalyDispatch,
    PendingOnboarding,
)
from modules.hr.use_cases.onboarding_anomalies import _recipients, refresh_onboarding_anomalies


@pytest.mark.django_db
@pytest.mark.parametrize("day", [5, 10, 11, 12, 13, 14, 15, 20, 30])
def test_daily_hr_reminders_and_regular_recipients_merge_duplicate_scans(
    settings, monkeypatch, day
):
    activate_granular_permissions()
    settings.HR_ONBOARDING_ENABLED = True
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    hr, person = create_ready_actor(settings, suffix="reminder-hr")
    manager, manager_person = create_ready_actor(settings, suffix="reminder-manager")
    for recipient_person in (person, manager_person):
        for code in (
            "hr.view_onboarding_cases",
            "hr.manage_onboarding_cases",
            "hr.manage_onboarding_candidate_scope",
        ):
            grant_operation(recipient_person, code)
    settings.HR_ONBOARDING_BUSINESS_OWNER_USER_ID = hr.pk
    department = manager_person.organization
    department.manager_user = manager
    department.save(update_fields=["manager_user"])
    candidate = Candidate.objects.create(
        source_key="local-candidate-sample:reminder",
        training_department=department,
        details={"name": "合成测试候选人"},
    )
    onboarding = PendingOnboarding.objects.create(
        details={"local_training_candidate_id": str(candidate.pk)}
    )
    monkeypatch.setattr(
        "modules.hr.use_cases.local_onboarding_account.list_local_onboarding_accounts",
        lambda actor: [
            {
                "id": onboarding.pk,
                "account": {},
                "contract_status": "unsigned",
                "material_check": {"state": "INCOMPLETE"},
            }
        ],
    )
    regular = day in {5, 10, 15, 20, 30}
    expected = 6 if regular else 2
    for _ in range(2):
        rows = refresh_onboarding_anomalies(hr, run_date=date(2026, 11, day))
        assert len(rows) == expected
    assert OnboardingAnomaly.objects.exclude(kind="INTENT_UNCONFIRMED").count() == expected
    assert OnboardingAnomaly.objects.filter(kind="INTENT_UNCONFIRMED").count() == 2
    assert (
        OnboardingAnomalyDispatch.objects.exclude(anomaly__kind="INTENT_UNCONFIRMED").count()
        == expected
    )
    assert {row.recipient_user_id for row in rows} == ({hr.pk, manager.pk} if regular else {hr.pk})
    hr_dispatch = OnboardingAnomalyDispatch.objects.get(
        anomaly__kind="INTENT_UNCONFIRMED", recipient_user=hr
    )
    assert hr_dispatch.state == "SENT"
    assert hr_dispatch.attempt_count == 1
    task_id = int(hr_dispatch.provider_reference)
    assert task_id in {row["id"] for row in approval.todos(hr)["items"]}
    assert approval.todo_detail(hr, task_id)["onboarding_id"] == onboarding.pk
    assert task_id not in {row["id"] for row in approval.todos(manager)["items"]}
    if not regular:
        assert all(row.priority for row in rows)
        assert {row.kind for row in rows} == {"CONTRACT_UNSIGNED", "MATERIAL_INCOMPLETE"}
    department.manager_user = hr
    department.save(update_fields=["manager_user"])
    candidate.refresh_from_db()
    recipients = _recipients(candidate)
    assert len(recipients) == 1
    assert recipients[0][2].pk == hr.pk
    refresh_onboarding_anomalies(hr, run_date=date(2026, 11, day))
    intent = OnboardingAnomaly.objects.filter(kind="INTENT_UNCONFIRMED")
    assert list(intent.filter(state="OPEN").values_list("recipient_user_id", flat=True)) == [hr.pk]
    retired = intent.get(recipient_user=manager)
    assert retired.state == "RESOLVED"
    assert retired.dispatches.get().state == "NOT_REQUIRED"
