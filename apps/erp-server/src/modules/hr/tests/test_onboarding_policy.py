from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from modules.hr.onboarding_policy import (
    ActivationTimeout,
    ContractLaunchDecision,
    ContractSigningEvidence,
    ContractSigningStatus,
    OnboardingChecklistStatus,
    OnboardingEvidence,
    account_activation_timeout,
    decide_contract_launch,
    onboarding_blockers,
    onboarding_checklist_state,
    resolve_contract_signing_status,
)

COMPLETE = OnboardingEvidence(
    training_passed=True,
    hiring_confirmed=True,
    account_activated=True,
    personal_data_complete=True,
    identity_verified=True,
    department_confirmed=True,
    position_confirmed=True,
    work_location_confirmed=True,
    manager_confirmed=True,
)


def test_complete_onboarding_evidence_allows_creation_before_signing():
    assert onboarding_blockers(COMPLETE) == ()


@pytest.mark.parametrize("stop", ["abandoned", "exited"])
def test_late_account_activation_does_not_remove_existing_stop(stop):
    assert onboarding_blockers(replace(COMPLETE, **{stop: True})) == (stop,)


def test_reports_personal_and_assignment_gaps_separately():
    evidence = replace(
        COMPLETE,
        personal_data_complete=False,
        department_confirmed=False,
        position_confirmed=False,
        work_location_confirmed=False,
        manager_confirmed=False,
    )
    assert onboarding_blockers(evidence) == (
        "personal_data",
        "department",
        "position",
        "work_location",
        "manager",
    )


def test_account_creation_without_activation_blocks_creation():
    assert onboarding_blockers(replace(COMPLETE, account_activated=False)) == (
        "account_activation",
    )


@pytest.mark.parametrize(
    ("hours", "activated", "built", "abandoned", "expected"),
    [
        (72, False, False, False, ActivationTimeout.CONTINUE),
        (73, False, False, False, ActivationTimeout.ABANDONED),
        (73, None, False, False, ActivationTimeout.REVIEW),
        (73, False, True, False, ActivationTimeout.CONTINUE),
        (73, True, False, True, ActivationTimeout.ABANDONED),
        (-1, False, False, False, ActivationTimeout.REVIEW),
    ],
)
def test_account_activation_timeout(hours, activated, built, abandoned, expected):
    created_at = datetime(2026, 11, 12, tzinfo=UTC)
    assert (
        account_activation_timeout(
            created_at=created_at,
            checked_at=created_at + timedelta(hours=hours),
            account_activated=activated,
            already_built=built,
            already_abandoned=abandoned,
        )
        == expected
    )


def test_missing_creation_time_requires_review():
    assert (
        account_activation_timeout(
            created_at=None,
            checked_at=datetime(2026, 11, 12, tzinfo=UTC),
            account_activated=False,
            already_built=False,
            already_abandoned=False,
        )
        == ActivationTimeout.REVIEW
    )


@pytest.mark.parametrize(
    ("saved", "exited", "previous", "signing", "expected"),
    [
        (False, False, False, ContractSigningStatus.SIGNED, OnboardingChecklistStatus.IN_PROGRESS),
        (False, False, False, ContractSigningStatus.UNKNOWN, OnboardingChecklistStatus.IN_PROGRESS),
        (True, False, False, ContractSigningStatus.SIGNED, OnboardingChecklistStatus.COMPLETED),
        (
            True,
            False,
            False,
            ContractSigningStatus.UNKNOWN,
            OnboardingChecklistStatus.AWAITING_CONTRACT,
        ),
        (False, True, False, ContractSigningStatus.UNKNOWN, OnboardingChecklistStatus.TERMINATED),
        (True, True, True, ContractSigningStatus.UNKNOWN, OnboardingChecklistStatus.COMPLETED),
    ],
)
def test_checklist_status_follows_saved_facts(saved, exited, previous, signing, expected):
    evidence = replace(COMPLETE, exited=exited)
    result = onboarding_checklist_state(
        evidence,
        personnel_saved=saved,
        exit_completed=exited,
        signing_status=signing,
        previously_completed=previous,
    )
    assert result.status == expected
    if not previous:
        assert result.signing_status == signing


def test_abandonment_alone_keeps_pending_exit_visible():
    result = onboarding_checklist_state(
        replace(COMPLETE, abandoned=True),
        personnel_saved=False,
        exit_completed=False,
        signing_status=ContractSigningStatus.UNKNOWN,
    )
    assert result.status == OnboardingChecklistStatus.IN_PROGRESS
    assert result.blockers == ("abandoned",)


@pytest.mark.parametrize(
    ("task_id", "number", "mce", "status", "expected"),
    [
        ("task-1", "R-1", None, "已完成", ContractSigningStatus.SIGNED),
        ("task-1", None, "MCE-1", "已完成", ContractSigningStatus.SIGNED),
        ("task-1", None, None, "已完成", ContractSigningStatus.UNKNOWN),
        ("task-1", "R-other", "MCE-1", "已完成", ContractSigningStatus.UNKNOWN),
        ("old-task", "R-1", None, "已完成", ContractSigningStatus.UNKNOWN),
        ("task-1", "R-1", None, "已签署", ContractSigningStatus.UNKNOWN),
        ("task-1", "R-1", None, "签署中", ContractSigningStatus.UNSIGNED),
    ],
)
def test_signing_status_requires_the_current_task_and_person(
    task_id, number, mce, status, expected
):
    assert (
        resolve_contract_signing_status(
            ContractSigningEvidence(task_id, status, number, mce),
            expected_task_id="task-1",
            recruitment_number="R-1",
            expected_mce="MCE-1",
        )
        == expected
    )


def test_signing_status_keeps_known_result_after_exit_or_late_receipt():
    assert (
        resolve_contract_signing_status(
            ContractSigningEvidence("task-1", "已完成", "R-1"),
            expected_task_id="task-1",
            recruitment_number="R-1",
            previous=ContractSigningStatus.UNSIGNED,
            exit_completed=True,
        )
        == ContractSigningStatus.UNSIGNED
    )
    assert (
        resolve_contract_signing_status(
            ContractSigningEvidence("task-1", "签署中", "R-1"),
            expected_task_id="task-1",
            recruitment_number="R-1",
            previous=ContractSigningStatus.SIGNED,
        )
        == ContractSigningStatus.SIGNED
    )


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({}, ContractLaunchDecision.LAUNCH),
        ({"account_activated": False}, ContractLaunchDecision.WAIT),
        ({"signing_materials_ready": False}, ContractLaunchDecision.WAIT),
        ({"signing_configuration_verified": False}, ContractLaunchDecision.WAIT),
        ({"has_verified_task": True}, ContractLaunchDecision.REUSE),
        ({"has_unresolved_attempt": True}, ContractLaunchDecision.RECONCILE),
        (
            {"has_verified_task": True, "has_unresolved_attempt": True},
            ContractLaunchDecision.RECONCILE,
        ),
        (
            {"current_onboarding": False, "has_verified_task": True},
            ContractLaunchDecision.STOP,
        ),
    ],
)
def test_contract_launch_decision(overrides, expected):
    inputs = {
        "current_onboarding": True,
        "account_activated": True,
        "signing_materials_ready": True,
        "signing_configuration_verified": True,
    }
    assert decide_contract_launch(**(inputs | overrides)) == expected
