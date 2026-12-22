import json
import logging
from dataclasses import replace
from datetime import date, timedelta
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

import httpx
import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.utils import timezone
from ninja.errors import HttpError
from pypdf import PdfWriter

from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.candidate_sample_schemas import (
    LocalContractTerminationInput,
    LocalContractTermsInput,
)
from modules.hr.contract_execution_policy import contract_execution
from modules.hr.models import (
    Candidate,
    EmploymentContract,
    OnboardingAnomaly,
    OnboardingAnomalyDispatch,
    PendingOnboarding,
    Person,
)
from modules.integration.adapters.fadada import FadadaClient
from modules.integration.adapters.fadada_template import FadadaTemplateLauncher
from modules.integration.direct_contract_types import (
    DirectContractNonCreationEvidence,
    DirectContractPreparation,
    DirectContractResult,
)


@pytest.fixture
def onboarding(settings):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    person = Person.objects.create(
        name="Synthetic person",
        employment_status=Person.EmploymentStatus.PENDING_ONBOARDING,
    )
    candidate = Candidate.objects.create(source_key="local-candidate-sample:contract-projection")
    return PendingOnboarding.objects.create(
        person=person,
        details={
            "local_training_candidate_id": candidate.pk,
            "recruitment_number": "R-FASC",
            "feishu_account": {
                "activation_status": "activated",
                "checked_at": timezone.now().isoformat(),
            },
        },
    )


@pytest.fixture
def provider(monkeypatch, settings, onboarding):
    class Provider:
        def prepare(self, onboarding_id):
            assert onboarding_id == onboarding.pk
            return self.preparation

        def launch(self, payload):
            self.payloads.append(payload)
            if self.fail_launch:
                raise httpx.ReadTimeout("Synthetic timeout")
            return self.launcher.launch(payload)

        def read_result(self, task_id):
            assert task_id == "task-1"
            return self.result

        def read_signed_pdf(self, task_id):
            assert task_id == "task-1"
            return self.pdf

    def send(request):
        data = (
            {"accessToken": "synthetic-token"}
            if request.url.path == "/service/get-access-token"
            else {"signTaskId": "task-1"}
        )
        return httpx.Response(200, json={"code": "100000", "data": data})

    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    instance = Provider()
    instance.preparation = DirectContractPreparation(
        person_id=onboarding.person_id,
        account_activated=True,
        materials_ready=True,
        configuration_verified=True,
        existing_task=False,
        template_payload={"signTemplateId": "synthetic-template"},
    )
    instance.payloads = []
    instance.fail_launch = False
    instance.pdf = None

    with httpx.Client(transport=httpx.MockTransport(send)) as http:
        instance.launcher = FadadaTemplateLauncher(
            FadadaClient(
                service_url="https://fasc.example.test",
                app_id="synthetic-app",
                app_secret="synthetic-secret",
                http=http,
            )
        )
        monkeypatch.setattr(
            "modules.integration.services.get_direct_contract_provider", lambda: instance
        )
        yield instance


@pytest.mark.django_db
def test_direct_contract_launch_writeback_and_archive(
    onboarding, provider, django_capture_on_commit_callbacks, django_user_model
):
    with django_capture_on_commit_callbacks(execute=True):
        services.request_direct_onboarding_contract(onboarding.pk)
        assert not EmploymentContract.objects.exists()
    contract = EmploymentContract.objects.get()
    assert contract.details["task_id"] == "task-1"
    reference = contract.details["reference"]
    assert provider.payloads == [
        {
            "signTemplateId": "synthetic-template",
            "autoStart": True,
            "transReferenceId": reference,
        }
    ]
    provider.result = DirectContractResult(
        task_id="task-1",
        person_id=onboarding.person_id,
        reference="different-onboarding",
        raw_status="test-complete",
        completed_at=timezone.now(),
    )
    process = services.process_direct_onboarding_contract
    assert process(onboarding.pk) == "needs_review"
    onboarding.refresh_from_db()
    assert "direct_contract_status" not in onboarding.details

    provider.result = replace(provider.result, reference=reference)
    assert process(onboarding.pk) == "signed"
    onboarding.refresh_from_db()
    assert onboarding.details["direct_contract_status"] == "signed"

    completed_result = provider.result
    provider.result = replace(completed_result, completed_at=None)
    assert process(onboarding.pk) == "signed"
    provider.result = replace(completed_result, contract_number="contract-1")
    provider.pdf = b"%PDF-1.7\nnot a complete PDF"
    assert process(onboarding.pk) == "signed"
    contract.refresh_from_db()
    assert contract.details["archive_issue"] == "invalid_pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    buffer = BytesIO()
    writer.write(buffer)
    provider.pdf = buffer.getvalue()
    assert process(onboarding.pk) == "archived"
    contract.refresh_from_db()
    assert contract.details["contract_number"] == "contract-1"
    actor = django_user_model.objects.create_superuser(username="contract-projection-admin")
    listed = services.list_local_onboarding_contracts(actor)[0]
    assert listed["contract_number"] == "contract-1"
    assert listed["archive_status"] == "archived"
    assert listed["execution"]["issue"] == "term_type_missing"

    assert listed["can_record_terms"] is True
    terms = LocalContractTermsInput(
        term_type="fixed",
        starts_on=date(2025, 1, 1),
        ends_on=date(2025, 12, 31),
        expected_revision=0,
        reason="Checked against the signed original",
    )
    assert services.record_local_onboarding_contract_terms(actor, onboarding.pk, terms)
    listed = services.list_local_onboarding_contracts(actor)[0]
    assert listed["execution"]["state"] == "expired"
    assert listed["execution"]["revision"] == 1
    assert listed["contract_status"] == "signed"
    with pytest.raises(HttpError) as conflict:
        services.record_local_onboarding_contract_terms(actor, onboarding.pk, terms)
    assert conflict.value.status_code == 409
    audit = BusinessOperation.objects.get(action="employment_contract.terms_recorded")
    assert audit.after["ends_on"] == "2025-12-31"
    assert audit.reason == terms.reason
    termination = LocalContractTerminationInput(
        effective_on=date(2025, 11, 20), expected_revision=1, reason="Verified termination"
    )
    assert services.record_local_onboarding_contract_termination(actor, onboarding.pk, termination)
    listed = services.list_local_onboarding_contracts(actor)[0]
    assert listed["execution"]["state"] == "terminated"
    assert listed["execution"]["termination_effective_on"] == termination.effective_on
    assert listed["execution"]["revision"] == 2
    assert "pdf_path" not in listed
    checklist = services.list_local_onboarding_accounts(actor)[0]
    assert checklist["account"]["activation_verified_at"]
    assert checklist["contract_status"] == "signed"
    assert checklist["can_simulate"] is False
    with default_storage.open(contract.details["pdf_path"], "rb") as archived:
        assert archived.read() == provider.pdf
    missing = PendingOnboarding.objects.create(
        details={
            "local_training_candidate_id": onboarding.details["local_training_candidate_id"],
        }
    )
    exported = services.export_local_onboarding_contracts(actor, [onboarding.pk, missing.pk])
    try:
        with ZipFile(BytesIO(b"".join(exported.streaming_content))) as archive:
            assert archive.read(f"contract-{contract.pk}.pdf") == provider.pdf
            index = json.loads(archive.read("manifest.json"))
            assert [item["onboarding_id"] for item in index] == [onboarding.pk, missing.pk]
            assert index[0]["issue"] is None
            assert index[1]["issue"]
    finally:
        with patch("django.http.response.signals.request_finished.send"):
            exported.close()
    assert (
        BusinessOperation.objects.get(action="employment_contract.originals_exported").after[
            "missing_count"
        ]
        == 1
    )
    with pytest.raises(HttpError) as unavailable:
        services.export_local_onboarding_contracts(actor, [missing.pk])
    assert unavailable.value.status_code == 409
    response = services.view_local_onboarding_contract_pdf(actor, onboarding.pk)
    try:
        assert response["Content-Type"] == "application/pdf"
        assert b"".join(response.streaming_content) == provider.pdf
    finally:
        # This service-level call has no real request lifecycle to close.
        with patch("django.http.response.signals.request_finished.send"):
            response.close()
    unauthorized = django_user_model.objects.create_user(username="no-contract-access")
    unauthorized.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="hr", codename__in=["view_pendingonboarding", "manage_people"]
        )
    )
    assert listed["can_view_original"] is True
    assert services.list_local_onboarding_contracts(unauthorized)[0]["can_view_original"] is False
    with pytest.raises(PermissionDenied):
        services.record_local_onboarding_contract_terms(unauthorized, onboarding.pk, terms)
    with pytest.raises(PermissionDenied):
        services.export_local_onboarding_contracts(unauthorized, [onboarding.pk])
    with pytest.raises(PermissionDenied):
        services.view_local_onboarding_contract_pdf(unauthorized, onboarding.pk)

    provider.result = replace(provider.result, completed_at=None)
    assert process(onboarding.pk) == "archived"
    assert len(provider.payloads) == EmploymentContract.objects.count() == 1


@pytest.mark.django_db
def test_terminal_provider_status_is_written_as_review_and_stops_polling(
    onboarding, provider, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        services.request_direct_onboarding_contract(onboarding.pk)
    contract = EmploymentContract.objects.get()
    provider.result = DirectContractResult(
        task_id="task-1",
        person_id=onboarding.person_id,
        reference=contract.details["reference"],
        raw_status="expired",
        task_completed=False,
    )

    assert services.process_direct_onboarding_contract(onboarding.pk) == "needs_review"
    contract.refresh_from_db()
    assert contract.details["state"] == "needs_review"
    assert contract.details["provider_status"] == "expired"
    assert contract.details["provider_terminal"] is True

    onboarding.refresh_from_db()
    assert onboarding.details["direct_contract_status"] == "failed"
    assert "过期" in onboarding.details["direct_contract_failure_reason"]
    anomaly = OnboardingAnomaly.objects.get(onboarding=onboarding)
    assert anomaly.kind == OnboardingAnomaly.Kind.CONTRACT_UNSIGNED
    assert anomaly.state == OnboardingAnomaly.State.NEEDS_REVIEW
    assert anomaly.priority is True
    assert "过期" in anomaly.reason
    assert OnboardingAnomalyDispatch.objects.get(anomaly=anomaly).state == "BLOCKED"


@pytest.mark.django_db
@pytest.mark.parametrize("terminal_status", ["task_terminated", "revoked"])
def test_terminal_contract_can_be_relaunched_once_and_stays_idempotent(
    onboarding, provider, django_user_model, django_capture_on_commit_callbacks, terminal_status
):
    with django_capture_on_commit_callbacks(execute=True):
        services.request_direct_onboarding_contract(onboarding.pk)
    contract = EmploymentContract.objects.get()
    first_reference = contract.details["reference"]
    provider.result = DirectContractResult(
        task_id="task-1",
        person_id=onboarding.person_id,
        reference=first_reference,
        raw_status=terminal_status,
        task_completed=False,
    )
    assert services.process_direct_onboarding_contract(onboarding.pk) == "needs_review"
    assert len(provider.payloads) == 1

    hr = django_user_model.objects.create_superuser(username="relaunch-contract")
    with pytest.raises(PermissionDenied):
        services.retry_terminal_direct_contract(
            django_user_model.objects.create_user(username="relaunch-denied"),
            onboarding.pk,
            reason="员工拒签",
        )
    with pytest.raises(HttpError, match="原因"):
        services.retry_terminal_direct_contract(hr, onboarding.pk, reason="  ")

    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        assert services.retry_terminal_direct_contract(hr, onboarding.pk, reason="员工拒签")
        # A second click must not schedule a second attempt.
        assert services.retry_terminal_direct_contract(hr, onboarding.pk, reason="员工拒签")
    assert len(callbacks) == 1
    contract.refresh_from_db()
    assert contract.details["state"] == "retry_ready"
    assert contract.details["task_id"] == ""
    assert contract.details["terminal_retry"]["reference"] == first_reference
    assert contract.details["terminal_retry"]["task_id"] == "task-1"
    assert "signed_at" not in contract.details
    onboarding.refresh_from_db()
    assert onboarding.details["direct_contract_status"] == "waiting"
    assert "direct_contract_failure_reason" not in onboarding.details
    assert (
        BusinessOperation.objects.filter(
            action="employment_contract.direct_retry_requested", object_id=contract.pk
        ).count()
        == 1
    )

    assert services.process_direct_onboarding_contract(onboarding.pk) == "launched"
    contract.refresh_from_db()
    second_reference = contract.details["reference"]
    assert second_reference != first_reference
    assert len(provider.payloads) == 2
    assert provider.payloads[-1]["transReferenceId"] == second_reference

    # The old task's result can no longer move the new attempt.
    assert services.process_direct_onboarding_contract(onboarding.pk) == "needs_review"
    contract.refresh_from_db()
    assert contract.details["state"] == "launched"

    # A second sweep on an in-flight task must not create another signing task.
    provider.result = DirectContractResult(
        task_id="task-1",
        person_id=onboarding.person_id,
        reference=second_reference,
        raw_status="签署中",
    )
    assert services.process_direct_onboarding_contract(onboarding.pk) == "launched"
    assert len(provider.payloads) == 2


@pytest.mark.django_db
@pytest.mark.parametrize("legacy_state", [None, "needs_review", "retry_ready"])
def test_abolishing_task_is_polled_and_never_reissued(
    onboarding,
    provider,
    django_user_model,
    django_capture_on_commit_callbacks,
    settings,
    legacy_state,
):
    settings.FADADA_ONBOARDING_PROVIDER_FACTORY = "synthetic"
    actor = django_user_model.objects.create_superuser(username="abolishing-guard")
    assert services.process_direct_onboarding_contract(onboarding.pk) == "launched"
    contract = EmploymentContract.objects.get()
    reference = contract.details["reference"]
    provider.result = DirectContractResult(
        task_id="task-1",
        person_id=onboarding.person_id,
        reference=reference,
        raw_status="abolishing",
        task_completed=False,
    )
    if legacy_state == "needs_review":
        contract.details.update(
            state="needs_review", provider_status="abolishing", provider_terminal=True
        )
        onboarding.refresh_from_db()
        onboarding.details.update(
            direct_contract_status="failed",
            direct_contract_provider_status="abolishing",
            direct_contract_failure_reason="法大大签署任务正在作废",
        )
        onboarding.save(update_fields=["details"])
    elif legacy_state == "retry_ready":
        contract.details.update(
            state="retry_ready",
            task_id="",
            terminal_retry={
                "reference": reference,
                "task_id": "task-1",
                "provider_status": "abolishing",
            },
        )
    contract.save(update_fields=["details"])
    assert not services.list_local_onboarding_contracts(actor)[0]["can_relaunch"]
    with pytest.raises(HttpError) as exc:
        services.retry_terminal_direct_contract(actor, onboarding.pk, reason="作废未完成")
    assert exc.value.status_code == 409
    with django_capture_on_commit_callbacks(execute=True):
        assert services.queue_direct_contract_followups() == 1
    contract.refresh_from_db()
    onboarding.refresh_from_db()
    assert contract.details["state"] == "launched"
    assert contract.details["provider_status"] == "abolishing"
    assert not contract.details.get("provider_terminal")
    assert "terminal_retry" not in contract.details
    assert contract.details["task_id"] == "task-1"
    assert contract.details["reference"] == reference
    assert "direct_contract_failure_reason" not in onboarding.details
    assert not OnboardingAnomaly.objects.filter(onboarding=onboarding).exists()
    with pytest.raises(HttpError, match="明确终止"):
        services.retry_terminal_direct_contract(actor, onboarding.pk, reason="继续重发")
    assert services.process_direct_onboarding_contract(onboarding.pk) == "launched"
    assert len(provider.payloads) == 1

    provider.result = replace(provider.result, raw_status="revoked")
    assert services.process_direct_onboarding_contract(onboarding.pk, followup_only=True) == (
        "needs_review"
    )
    assert services.list_local_onboarding_contracts(actor)[0]["can_relaunch"]


@pytest.mark.django_db
def test_relaunch_is_refused_while_the_task_is_still_running(
    onboarding, provider, django_user_model, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        services.request_direct_onboarding_contract(onboarding.pk)
    contract = EmploymentContract.objects.get()
    provider.result = DirectContractResult(
        task_id="task-1",
        person_id=onboarding.person_id,
        reference=contract.details["reference"],
        raw_status="签署中",
    )
    assert services.process_direct_onboarding_contract(onboarding.pk) == "launched"

    hr = django_user_model.objects.create_superuser(username="relaunch-guard")
    with pytest.raises(HttpError, match="明确终止"):
        services.retry_terminal_direct_contract(hr, onboarding.pk, reason="催一下")
    contract.refresh_from_db()
    assert contract.details["state"] == "launched"
    assert len(provider.payloads) == 1


@pytest.mark.django_db
def test_uncertain_launch_requires_review_and_does_not_resend(
    onboarding, provider, caplog, monkeypatch
):
    monkeypatch.setattr(logging.getLogger("modules.hr.onboarding"), "propagate", True)
    provider.fail_launch = True
    with pytest.raises(RuntimeError, match="requires reconciliation"):
        services.process_direct_onboarding_contract(onboarding.pk)
    assert services.process_direct_onboarding_contract(onboarding.pk) == "needs_review"
    assert len(provider.payloads) == 1
    assert "step=launch result=failed" in caplog.text
    assert "result=launch_needs_review" in caplog.text
    assert "Synthetic timeout" not in caplog.text


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("override", "expected"),
    [
        ({"account_activated": False}, "waiting"),
        ({"configuration_verified": False}, "waiting"),
        ({"existing_task": True}, "needs_review"),
    ],
)
def test_direct_contract_waits_for_verified_evidence(onboarding, provider, override, expected):
    provider.preparation = replace(provider.preparation, **override)
    assert services.process_direct_onboarding_contract(onboarding.pk) == expected
    assert not provider.payloads
    assert not EmploymentContract.objects.exists()


@pytest.mark.django_db
def test_scheduled_followup_archives_without_starting_another_contract(
    onboarding, provider, settings, django_capture_on_commit_callbacks
):
    settings.FADADA_ONBOARDING_PROVIDER_FACTORY = "synthetic"
    assert (
        services.process_direct_onboarding_contract(onboarding.pk, followup_only=True) == "waiting"
    )
    assert not provider.payloads
    assert services.process_direct_onboarding_contract(onboarding.pk) == "launched"
    contract = EmploymentContract.objects.get()
    provider.result = DirectContractResult(
        task_id="task-1",
        person_id=onboarding.person_id,
        reference=contract.details["reference"],
        raw_status="test-complete",
        completed_at=timezone.now(),
    )
    EmploymentContract.objects.create(
        details={**contract.details, "task_id": "old-task", "state": "launched"}
    )

    with django_capture_on_commit_callbacks(execute=True):
        assert services.queue_direct_contract_followups() == 1
    contract.refresh_from_db()
    assert contract.details["archive_issue"] == "file_missing"
    onboarding.person.refresh_from_db()
    assert onboarding.person.employment_status == Person.EmploymentStatus.EMPLOYED
    assert services.queue_direct_contract_followups() == 0

    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    buffer = BytesIO()
    writer.write(buffer)
    provider.pdf = buffer.getvalue()
    EmploymentContract.objects.filter(pk=contract.pk).update(next_followup_at=None)
    with (
        patch.object(default_storage, "save", side_effect=OSError("Synthetic storage failure")),
        django_capture_on_commit_callbacks(execute=True),
    ):
        assert services.queue_direct_contract_followups() == 1
    contract.refresh_from_db()
    assert contract.details["state"] == "signed"
    assert contract.details["archive_issue"] == "storage_failed"

    EmploymentContract.objects.filter(pk=contract.pk).update(next_followup_at=None)
    with django_capture_on_commit_callbacks(execute=True):
        assert services.queue_direct_contract_followups() == 1
    contract.refresh_from_db()
    assert contract.details["state"] == "archived"

    provider.result = replace(provider.result, contract_number="contract-1")
    EmploymentContract.objects.filter(pk=contract.pk).update(next_followup_at=None)
    with django_capture_on_commit_callbacks(execute=True):
        assert services.queue_direct_contract_followups() == 1
    contract.refresh_from_db()
    assert contract.details["contract_number"] == "contract-1"
    EmploymentContract.objects.filter(pk=contract.pk).update(next_followup_at=None)
    assert services.queue_direct_contract_followups() == 0
    Person.objects.filter(pk=onboarding.person_id).update(
        employment_status=Person.EmploymentStatus.PENDING_ONBOARDING
    )
    with django_capture_on_commit_callbacks(execute=True):
        assert services.queue_direct_contract_followups() == 1
    onboarding.person.refresh_from_db()
    assert onboarding.person.employment_status == Person.EmploymentStatus.EMPLOYED
    assert len(provider.payloads) == 1


@pytest.mark.parametrize(
    ("signing_status", "term_type", "ends_on", "today", "expected"),
    [
        ("signed", "fixed", "2026-11-30", date(2026, 11, 9), ("not_effective", None)),
        ("signed", "fixed", "2026-11-30", date(2026, 11, 10), ("in_effect", None)),
        ("signed", "fixed", "2026-11-30", date(2026, 11, 30), ("in_effect", None)),
        ("signed", "fixed", "2026-11-30", date(2026, 12, 1), ("expired", None)),
        ("signed", "open_ended", None, date(2026, 12, 1), ("in_effect", None)),
        ("signed", "fixed", None, date(2026, 12, 1), ("needs_review", "end_date_missing")),
        (
            "signed",
            "open_ended",
            "2026-11-30",
            date(2026, 12, 1),
            ("needs_review", "term_conflict"),
        ),
        (
            "unknown",
            "fixed",
            "2026-11-30",
            date(2026, 11, 10),
            ("needs_review", "signature_unknown"),
        ),
        ("unsigned", "fixed", "2026-11-30", date(2026, 11, 10), ("awaiting_signature", None)),
    ],
)
def test_contract_term_execution_boundaries(signing_status, term_type, ends_on, today, expected):
    result = contract_execution(
        signing_status,
        {"term_type": term_type, "starts_on": "2026-11-10", "ends_on": ends_on},
        today=today,
    )
    assert (result["state"], result["issue"]) == expected


def test_termination_changes_execution_on_the_effective_day():
    terms = {
        "term_type": "fixed",
        "starts_on": "2026-11-10",
        "ends_on": "2026-11-30",
        "termination_effective_on": "2026-11-20",
    }
    assert contract_execution("signed", terms, today=date(2026, 11, 19))["state"] == "in_effect"
    assert contract_execution("signed", terms, today=date(2026, 11, 20))["state"] == "terminated"


@pytest.mark.parametrize("replacement", ["2026-11-10", "2025-01-01", "0001-01-01"])
def test_invalid_replacement_never_projects_a_negative_execution_period(replacement):
    terms = {
        "term_type": "fixed",
        "starts_on": "2026-11-10",
        "ends_on": "2026-12-31",
        "replacement_effective_on": replacement,
    }
    result = contract_execution("signed", terms, today=date(2026, 11, 20))
    assert (result["state"], result["issue"]) == ("needs_review", "term_conflict")
    assert result["ends_on"] == date(2026, 12, 31)


def test_replacement_changes_execution_on_the_effective_day():
    terms = {
        "term_type": "fixed",
        "starts_on": "2026-11-10",
        "ends_on": "2026-12-31",
        "replacement_effective_on": "2026-11-20",
    }
    assert contract_execution("signed", terms, today=date(2026, 11, 19))["state"] == "in_effect"
    assert contract_execution("signed", terms, today=date(2026, 11, 20))["state"] == "superseded"


@pytest.mark.django_db
def test_recover_existing_task_after_timeout_requires_verified_reference_and_person(
    onboarding, provider, django_user_model, django_capture_on_commit_callbacks
):
    provider.fail_launch = True
    with pytest.raises(RuntimeError, match="requires reconciliation"):
        services.process_direct_onboarding_contract(onboarding.pk)
    contract = EmploymentContract.objects.get()
    assert contract.details["state"] == "needs_review"
    assert contract.details["task_id"] is None

    hr = django_user_model.objects.create_superuser(username="recover-contract-task")
    denied = django_user_model.objects.create_user(username="recover-scope-denied")
    with pytest.raises(PermissionDenied):
        services.recover_direct_contract(denied, onboarding.pk, task_id="task-1", reason="checked")
    assert (
        services.list_local_onboarding_contracts(hr)[0]["recovery_reference"]
        == contract.details["reference"]
    )
    result = DirectContractResult(
        task_id="task-1",
        person_id=onboarding.person_id,
        reference=contract.details["reference"],
        raw_status="completed",
        completed_at=timezone.now(),
    )
    for bad in (replace(result, person_id=999), replace(result, reference="other-request")):
        provider.result = bad
        with pytest.raises(HttpError, match="不匹配"):
            services.recover_direct_contract(hr, onboarding.pk, task_id="task-1", reason="checked")
    contract.refresh_from_db()
    assert contract.details["task_id"] is None
    provider.result = result

    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        assert services.recover_direct_contract(
            hr, onboarding.pk, task_id="task-1", reason="checked"
        )
        assert services.recover_direct_contract(
            hr, onboarding.pk, task_id="task-1", reason="checked"
        )
    assert len(callbacks) == 1
    contract.refresh_from_db()
    onboarding.person.refresh_from_db()
    assert contract.details["task_id"] == "task-1"
    assert contract.details["state"] == "signed"
    assert onboarding.person.employment_status == Person.EmploymentStatus.EMPLOYED
    assert len(provider.payloads) == 1
    assert (
        BusinessOperation.objects.filter(
            action="employment_contract.direct_task_recovered", object_id=contract.pk
        ).count()
        == 1
    )


@pytest.mark.django_db
def test_contract_retry_requires_final_non_creation_and_survives_a_lost_publish(
    onboarding, provider, django_user_model, django_capture_on_commit_callbacks, settings
):
    settings.FADADA_ONBOARDING_PROVIDER_FACTORY = "configured"
    provider.fail_launch = True
    with pytest.raises(RuntimeError, match="requires reconciliation"):
        services.process_direct_onboarding_contract(onboarding.pk)
    contract = EmploymentContract.objects.get()
    original_reference = contract.details["reference"]
    hr = django_user_model.objects.create_superuser(username="verify-non-creation")
    denied = django_user_model.objects.create_user(username="verify-non-creation-denied")
    request = {"reference": original_reference, "reason": "Checked with the signing provider"}
    with pytest.raises(PermissionDenied):
        services.approve_direct_contract_retry(denied, onboarding.pk, **request)
    with pytest.raises(HttpError) as missing_verifier:
        services.approve_direct_contract_retry(hr, onboarding.pk, **request)
    assert missing_verifier.value.status_code == 503

    evidence = DirectContractNonCreationEvidence(
        reference=original_reference,
        person_id=onboarding.person_id,
        evidence_id="confirmed-rejection-1",
        confirmed_at=timezone.now(),
    )
    for unverified in (
        None,
        replace(evidence, reference="unrelated"),
        replace(evidence, person_id=999),
        replace(evidence, confirmed_at=timezone.now() - timedelta(hours=1)),
    ):
        provider.confirm_non_creation = lambda _reference, value=unverified: value
        with pytest.raises(HttpError) as refused:
            services.approve_direct_contract_retry(hr, onboarding.pk, **request)
        assert refused.value.status_code == 409
    assert services.process_direct_onboarding_contract(onboarding.pk) == "needs_review"
    assert len(provider.payloads) == 1

    provider.confirm_non_creation = lambda _reference: evidence
    with django_capture_on_commit_callbacks(execute=False) as pending:
        assert services.approve_direct_contract_retry(hr, onboarding.pk, **request)
        assert services.approve_direct_contract_retry(hr, onboarding.pk, **request)
    assert len(pending) == 1
    contract.refresh_from_db()
    assert contract.details["state"] == "retry_ready"
    assert services.list_local_onboarding_contracts(hr)[0]["launch_status"] == "retry_ready"
    with django_capture_on_commit_callbacks(execute=False) as recovered:
        assert services.queue_direct_contract_followups() == 1
        assert services.queue_direct_contract_followups() == 0
    assert len(recovered) == 1

    provider.preparation = replace(provider.preparation, materials_ready=False)
    assert services.process_direct_onboarding_contract(onboarding.pk) == "waiting"
    assert len(provider.payloads) == 1
    provider.preparation = replace(provider.preparation, materials_ready=True)
    provider.fail_launch = False
    assert services.process_direct_onboarding_contract(onboarding.pk) == "launched"
    contract.refresh_from_db()
    assert contract.details["task_id"] == "task-1"
    assert contract.details["reference"] != original_reference
    assert contract.details["non_creation_confirmations"][0]["reference"] == original_reference
    assert EmploymentContract.objects.count() == 1
    assert len(provider.payloads) == 2
    assert provider.payloads[1]["transReferenceId"] == contract.details["reference"]
    assert services.approve_direct_contract_retry(hr, onboarding.pk, **request)
    audit = BusinessOperation.objects.get(
        action="employment_contract.direct_retry_approved", object_id=contract.pk
    )
    assert audit.after["launch_reference"] == original_reference
    assert audit.after["provider_evidence_id"] == evidence.evidence_id


@pytest.mark.django_db
def test_new_existing_task_evidence_stops_an_approved_retry(
    onboarding, provider, django_user_model
):
    provider.fail_launch = True
    with pytest.raises(RuntimeError, match="requires reconciliation"):
        services.process_direct_onboarding_contract(onboarding.pk)
    contract = EmploymentContract.objects.get()
    hr = django_user_model.objects.create_superuser(username="retry-now-existing")
    provider.confirm_non_creation = lambda reference: DirectContractNonCreationEvidence(
        reference, onboarding.person_id, "final-reject", timezone.now()
    )
    assert services.approve_direct_contract_retry(
        hr, onboarding.pk, reference=contract.details["reference"], reason="Checked"
    )
    provider.preparation = replace(provider.preparation, existing_task=True)
    assert services.process_direct_onboarding_contract(onboarding.pk) == "needs_review"
    provider.preparation = replace(provider.preparation, existing_task=False)
    assert services.process_direct_onboarding_contract(onboarding.pk) == "needs_review"
    assert len(provider.payloads) == 1
    row = services.list_local_onboarding_contracts(hr)[0]
    assert row["launch_status"] == "needs_review"
    assert not row["can_verify_retry"]


@pytest.mark.django_db
def test_multi_template_block_reason_prevents_claim_and_launch_records_contract_and_template_audit(
    onboarding, provider, django_user_model
):
    onboarding.person.employment_type = "STUDENT_INTERN"
    onboarding.person.save(update_fields=["employment_type"])
    onboarding.details = {**onboarding.details, "formal_candidate_source": "feishu-candidate:s:1"}
    onboarding.save(update_fields=["details"])

    blocked_prep = replace(
        provider.preparation,
        configuration_verified=False,
        template_payload={},
        block_reason="intern_type_unconfirmed",
    )
    provider.preparation = blocked_prep
    assert services.process_direct_onboarding_contract(onboarding.pk) == "waiting"
    assert not EmploymentContract.objects.exists()
    onboarding.refresh_from_db()
    assert onboarding.details["contract_block_reason"] == "intern_type_unconfirmed"

    hr = django_user_model.objects.create_superuser(username="blocked-reason-viewer")
    blocked_rows = [
        item for item in services.list_local_onboarding_accounts(hr) if item["id"] == onboarding.pk
    ]
    assert (
        blocked_rows
        and "请先区分「在校实习生」或「往届实习生」后再发起合同"
        in (blocked_rows[0]["contract_launch"]["missing"])
    )

    provider.preparation = DirectContractPreparation(
        person_id=onboarding.person_id,
        account_activated=True,
        materials_ready=True,
        configuration_verified=True,
        existing_task=False,
        template_payload={"signTemplateId": "tpl-student-intern"},
        block_reason="",
        contract_type="实习生协议",
    )
    assert services.process_direct_onboarding_contract(onboarding.pk) == "launched"
    contract = EmploymentContract.objects.get()
    assert contract.details["contract_type"] == "实习生协议"
    assert contract.details["employment_type_snapshot"] == "STUDENT_INTERN"
    assert contract.details["sign_template_id"] == "tpl-student-intern"
    onboarding.refresh_from_db()
    assert "contract_block_reason" not in onboarding.details
    audit = BusinessOperation.objects.get(
        action="employment_contract.direct_launch_claimed", object_id=contract.pk
    )
    assert audit.after == {
        "onboarding_id": onboarding.pk,
        "person_id": onboarding.person_id,
        "contract_type": "实习生协议",
        "employment_type_snapshot": "STUDENT_INTERN",
        "sign_template_id": "tpl-student-intern",
    }


@pytest.mark.django_db
def test_wp18_hybrid_mode_skips_legacy_launch_when_word_pdf_onboarding_exists(
    onboarding, provider, settings, monkeypatch
):
    """WP 1.8(a)：hybrid 模式下入职单已有在途/已签 2.18.0 合同，旧发起器必须跳过绝不双发。"""
    settings.CONTRACT_SIGNING_MODE = "hybrid"
    settings.FADADA_ONBOARDING_PROVIDER_FACTORY = "tests.fake.provider"

    wp_contract = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        details={
            "source": "fadada_word_pdf",
            "state": "launched",
            "task_id": "wp18-onb-task-1",
            "onboarding_id": onboarding.pk,
            "person_id": onboarding.person_id,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
        },
    )

    queued: list[int] = []
    monkeypatch.setattr(
        "modules.hr.services.request_direct_onboarding_contract",
        lambda oid, **kw: queued.append(oid),
    )
    monkeypatch.setattr(
        "modules.hr.services.queue_word_pdf_contract_followups",
        lambda: 0,
    )
    assert services.queue_direct_contract_followups() == 0
    assert onboarding.pk not in queued

    assert services.process_direct_onboarding_contract(onboarding.pk) == "stopped"
    assert provider.payloads == []
    assert EmploymentContract.objects.count() == 1

    # 已签外部认领合同同样阻断旧发起器
    wp_contract.render_mode = "external_claimed"
    wp_contract.details = {
        **wp_contract.details,
        "state": "archived",
        "signed_at": "2026-12-22T10:00:00+08:00",
    }
    wp_contract.save(update_fields=["render_mode", "details"])
    assert services.process_direct_onboarding_contract(onboarding.pk) == "stopped"
    assert provider.payloads == []
    assert EmploymentContract.objects.count() == 1

    # 明确终态失败且未签的 word_pdf 合同不误拦截旧发起器
    wp_contract.details = {
        "source": "fadada_word_pdf",
        "state": "failed",
        "onboarding_id": onboarding.pk,
        "person_id": onboarding.person_id,
    }
    wp_contract.save(update_fields=["details"])
    assert services.process_direct_onboarding_contract(onboarding.pk) == "launched"
    assert len(provider.payloads) == 1
