from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from django.utils import timezone

from modules.hr import services
from modules.hr.models import PendingOnboarding, Person


@pytest.fixture
def activation(monkeypatch, settings):
    settings.FEISHU_ONBOARDING_ACTIVATION_ENABLED = True
    monkeypatch.setattr(
        "modules.integration.services.onboarding_directory_app_id", lambda _: "cli_hr"
    )
    query = Mock(return_value="review")
    monkeypatch.setattr("modules.integration.services.read_onboarding_account_activation", query)
    enqueue = Mock()
    monkeypatch.setattr("modules.hr.tasks.verify_onboarding_feishu_activation_task.delay", enqueue)
    contract = Mock()
    monkeypatch.setattr("modules.hr.tasks.process_direct_onboarding_contract_task.delay", contract)
    return query, enqueue, contract


@pytest.mark.django_db
def test_event_and_poll_share_activation_check(activation, django_capture_on_commit_callbacks):
    query, enqueue, contract = activation
    row = PendingOnboarding.objects.create()
    with django_capture_on_commit_callbacks(execute=True):
        assert services.bind_onboarding_feishu_account(
            row.pk, tenant_key="tenant-a", open_id="ou_employee", employee_no="MCE100"
        )
    enqueue.assert_called_once_with(row.pk)
    enqueue.reset_mock()
    with django_capture_on_commit_callbacks(execute=True):
        services.enqueue_activation_for_feishu_event(
            app_id="cli_hr", tenant_key="another-tenant", open_id="ou_employee"
        )
    enqueue.assert_not_called()
    with django_capture_on_commit_callbacks(execute=True):
        services.enqueue_activation_for_feishu_event(
            app_id="cli_hr", tenant_key="tenant-a", open_id="ou_employee"
        )
    enqueue.assert_called_once_with(row.pk)

    assert services.verify_onboarding_feishu_activation(row.pk) == "review"
    contract.assert_not_called()
    row.refresh_from_db()
    assert row.details["feishu_account"]["activation_status"] == "review"

    query.return_value = "waiting"
    assert services.verify_onboarding_feishu_activation(row.pk) == "waiting"
    query.assert_called_with(
        app_id="cli_hr", tenant_key="tenant-a", open_id="ou_employee", employee_no="MCE100"
    )
    contract.assert_not_called()

    enqueue.reset_mock()
    with django_capture_on_commit_callbacks(execute=True):
        assert services.poll_onboarding_feishu_activation() == 1
    enqueue.assert_called_once_with(row.pk)
    query.return_value = "activated"
    with django_capture_on_commit_callbacks(execute=True):
        assert services.verify_onboarding_feishu_activation(row.pk) == "activated"
        assert services.verify_onboarding_feishu_activation(row.pk) == "skipped"
    contract.assert_called_once_with(row.pk)
    row.refresh_from_db()
    assert row.details["feishu_account"]["activation_status"] == "activated"
    assert row.details["feishu_account"]["checked_at"]
    assert services.poll_onboarding_feishu_activation() == 0


@pytest.mark.django_db
def test_terminated_case_is_not_checked(activation, django_capture_on_commit_callbacks):
    query, _, contract = activation
    row = PendingOnboarding.objects.create()
    services.bind_onboarding_feishu_account(
        row.pk, tenant_key="tenant-a", open_id="ou_employee", employee_no="MCE100"
    )
    row.status = "TERMINATED"
    row.save(update_fields=["status"])
    with django_capture_on_commit_callbacks(execute=True):
        assert services.poll_onboarding_feishu_activation() == 0
        assert services.verify_onboarding_feishu_activation(row.pk) == "skipped"
    query.assert_not_called()
    contract.assert_not_called()


@pytest.mark.django_db
def test_poll_does_not_apply_an_ambiguous_company_account(
    activation, django_capture_on_commit_callbacks
):
    query, _, contract = activation
    query.return_value = "activated"
    first = PendingOnboarding.objects.create()
    second = PendingOnboarding.objects.create()
    with django_capture_on_commit_callbacks(execute=True):
        for row in (first, second):
            services.bind_onboarding_feishu_account(
                row.pk, tenant_key="tenant-a", open_id="ou_employee", employee_no="MCE100"
            )
    with django_capture_on_commit_callbacks(execute=True):
        assert services.verify_onboarding_feishu_activation(first.pk) == "review"
    contract.assert_not_called()


@pytest.mark.django_db
def test_verified_timeout_keeps_abandonment_when_account_activates_late(
    activation, monkeypatch, django_capture_on_commit_callbacks
):
    query, _, contract = activation
    row = PendingOnboarding.objects.create()
    started = datetime(2026, 11, 10, tzinfo=UTC)
    clock = Mock(return_value=started)
    monkeypatch.setattr("django.utils.timezone.now", clock)
    assert services.bind_onboarding_feishu_account(
        row.pk,
        tenant_key="tenant-a",
        open_id="ou_employee",
        employee_no="MCE100",
        created_at=started,
    )
    query.return_value = "waiting"
    clock.return_value = started + timedelta(hours=72)
    assert services.verify_onboarding_feishu_activation(row.pk) == "waiting"
    row.refresh_from_db()
    assert "abandoned_at" not in row.details["local_account"]

    clock.return_value += timedelta(seconds=1)
    assert services.verify_onboarding_feishu_activation(row.pk) == "waiting"
    row.refresh_from_db()
    abandoned_at = row.details["local_account"]["abandoned_at"]
    query.return_value = "activated"
    with django_capture_on_commit_callbacks(execute=True):
        assert services.verify_onboarding_feishu_activation(row.pk) == "activated"
    row.refresh_from_db()
    assert row.details["local_account"]["abandoned_at"] == abandoned_at
    assert row.details["feishu_account"]["activation_status"] == "activated"
    contract.assert_not_called()


@pytest.mark.django_db
def test_initial_contract_publish_is_recovered_after_broker_failure(
    activation, settings, django_capture_on_commit_callbacks
):
    query, _, contract = activation
    settings.FADADA_ONBOARDING_PROVIDER_FACTORY = "configured"
    person = Person.objects.create(
        name="Pending hire",
        employee_no="MCE100",
        employment_status=Person.EmploymentStatus.PENDING_ONBOARDING,
    )
    row = PendingOnboarding.objects.create(person=person)
    services.bind_onboarding_feishu_account(
        row.pk, tenant_key="tenant-a", open_id="ou_employee", employee_no="MCE100"
    )
    query.return_value = "activated"
    contract.side_effect = OSError("broker unavailable")
    with django_capture_on_commit_callbacks(execute=True):
        assert services.verify_onboarding_feishu_activation(row.pk) == "activated"
    row.refresh_from_db()
    assert row.details["feishu_account"]["activation_status"] == "activated"
    assert row.next_contract_launch_at > timezone.now()
    assert services.queue_direct_contract_followups() == 0

    contract.side_effect = None
    PendingOnboarding.objects.filter(pk=row.pk).update(next_contract_launch_at=timezone.now())
    with django_capture_on_commit_callbacks(execute=True):
        assert services.queue_direct_contract_followups() == 1
    assert contract.call_count == 2
    assert contract.call_args.args == (row.pk,)
    assert services.queue_direct_contract_followups() == 0
