from modules.annotation.project_status import (
    OPEN_PROJECT_STATUS_TRANSITIONS,
    PROJECT_STATUS_TRANSITIONS,
    ProjectStatus,
    can_transition_project_status,
    is_open_project_status_transition,
)


def test_operating_project_display_uses_current_label_without_changing_code():
    from modules.annotation.models import Project

    project = Project(status="OPERATING")
    assert project.get_status_display() == "进行中"
    assert project.status == "OPERATING"


def test_project_status_matrix_contains_only_frozen_states():
    assert set(ProjectStatus) == {
        ProjectStatus.WAITING_TRIAL,
        ProjectStatus.TRIAL,
        ProjectStatus.TRIAL_SUCCEEDED,
        ProjectStatus.RETROSPECTIVE,
        ProjectStatus.TRIAL_FAILED,
        ProjectStatus.ENDED,
        ProjectStatus.QUOTING,
        ProjectStatus.WAITING_QUOTE,
        ProjectStatus.ESTABLISHED,
        ProjectStatus.OPERATING,
        ProjectStatus.PAUSED,
        ProjectStatus.DELIVERY_COMPLETED,
        ProjectStatus.ACCEPTING,
        ProjectStatus.SETTLING,
        ProjectStatus.CLOSED,
        ProjectStatus.VOIDED,
        ProjectStatus.CANCELLED,
    }
    assert PROJECT_STATUS_TRANSITIONS[ProjectStatus.SETTLING] == frozenset({ProjectStatus.CLOSED})
    assert PROJECT_STATUS_TRANSITIONS[ProjectStatus.TRIAL] >= {
        ProjectStatus.QUOTING,
        ProjectStatus.RETROSPECTIVE,
    }
    assert PROJECT_STATUS_TRANSITIONS[ProjectStatus.TRIAL_FAILED] >= {ProjectStatus.RETROSPECTIVE}
    assert PROJECT_STATUS_TRANSITIONS[ProjectStatus.RETROSPECTIVE] >= {ProjectStatus.ENDED}
    assert PROJECT_STATUS_TRANSITIONS[ProjectStatus.OPERATING] >= {
        ProjectStatus.PAUSED,
        ProjectStatus.DELIVERY_COMPLETED,
    }
    assert PROJECT_STATUS_TRANSITIONS[ProjectStatus.PAUSED] >= {
        ProjectStatus.OPERATING,
        ProjectStatus.DELIVERY_COMPLETED,
    }


def test_terminal_states_have_no_outgoing_transitions():
    for status in (
        ProjectStatus.ENDED,
        ProjectStatus.VOIDED,
        ProjectStatus.CANCELLED,
    ):
        assert PROJECT_STATUS_TRANSITIONS[status] == frozenset()


def test_only_v1_status_transition_is_open():
    assert {
        ProjectStatus.WAITING_TRIAL: frozenset({ProjectStatus.VOIDED})
    } == OPEN_PROJECT_STATUS_TRANSITIONS
    assert can_transition_project_status(ProjectStatus.WAITING_TRIAL, ProjectStatus.TRIAL)
    assert (
        is_open_project_status_transition(ProjectStatus.WAITING_TRIAL, ProjectStatus.TRIAL) is False
    )
    assert is_open_project_status_transition(ProjectStatus.WAITING_TRIAL, ProjectStatus.VOIDED)


def test_billing_completion_can_close_and_invoice_reversal_can_reopen_billing():
    assert PROJECT_STATUS_TRANSITIONS[ProjectStatus.DELIVERY_COMPLETED] == {ProjectStatus.CLOSED}
    assert PROJECT_STATUS_TRANSITIONS[ProjectStatus.CLOSED] == {ProjectStatus.DELIVERY_COMPLETED}
    assert not is_open_project_status_transition(
        ProjectStatus.DELIVERY_COMPLETED, ProjectStatus.CLOSED
    )
    assert not is_open_project_status_transition(
        ProjectStatus.CLOSED, ProjectStatus.DELIVERY_COMPLETED
    )
