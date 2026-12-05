from modules.annotation.project_status import (
    CURRENT_PROJECT_STATUS_VALUES,
    OPEN_PROJECT_STATUS_TRANSITIONS,
    PROJECT_STATUS_TRANSITIONS,
    ProjectStatus,
    can_transition_project_status,
    is_open_project_status_transition,
)


def test_current_status_set_excludes_legacy_values():
    assert not set(CURRENT_PROJECT_STATUS_VALUES).intersection(
        {
            ProjectStatus.WAITING_TRIAL,
            ProjectStatus.TRIAL_SUCCEEDED,
            ProjectStatus.TRIAL_FAILED,
            ProjectStatus.ESTABLISHED,
            ProjectStatus.ACCEPTING,
            ProjectStatus.SETTLING,
            ProjectStatus.DELIVERY_COMPLETED,
            ProjectStatus.VOIDED,
            ProjectStatus.CANCELLED,
        }
    )


def test_operating_project_display_uses_current_label_without_changing_code():
    from modules.annotation.models import Project

    project = Project(status="OPERATING")
    assert project.get_status_display() == "进行中"
    assert project.status == "OPERATING"


def test_project_status_matrix_uses_the_current_application_lifecycle():
    current_states = {
        ProjectStatus.TRIAL,
        ProjectStatus.RETROSPECTIVE,
        ProjectStatus.ENDED,
        ProjectStatus.QUOTING,
        ProjectStatus.WAITING_QUOTE,
        ProjectStatus.WAITING_START,
        ProjectStatus.OPERATING,
        ProjectStatus.PAUSED,
        ProjectStatus.STAGE_DELIVERED,
        ProjectStatus.FINAL_DELIVERED,
        ProjectStatus.CLOSED,
    }
    guarded_command_states = {
        ProjectStatus.WAITING_START,
        ProjectStatus.STAGE_DELIVERED,
        ProjectStatus.FINAL_DELIVERED,
    }
    assert set(CURRENT_PROJECT_STATUS_VALUES) == current_states
    assert set(PROJECT_STATUS_TRANSITIONS) >= current_states - guarded_command_states
    assert not can_transition_project_status(ProjectStatus.WAITING_TRIAL, ProjectStatus.TRIAL)
    assert not can_transition_project_status(ProjectStatus.TRIAL, ProjectStatus.CANCELLED)
    assert not can_transition_project_status(ProjectStatus.QUOTING, ProjectStatus.ESTABLISHED)
    assert not can_transition_project_status(ProjectStatus.OPERATING, ProjectStatus.ACCEPTING)
    assert not can_transition_project_status(ProjectStatus.SETTLING, ProjectStatus.CLOSED)
    assert PROJECT_STATUS_TRANSITIONS[ProjectStatus.TRIAL] >= {
        ProjectStatus.WAITING_QUOTE,
        ProjectStatus.RETROSPECTIVE,
    }
    assert PROJECT_STATUS_TRANSITIONS[ProjectStatus.RETROSPECTIVE] >= {ProjectStatus.ENDED}
    assert PROJECT_STATUS_TRANSITIONS[ProjectStatus.OPERATING] >= {
        ProjectStatus.PAUSED,
        ProjectStatus.CLOSED,
    }
    assert PROJECT_STATUS_TRANSITIONS[ProjectStatus.PAUSED] >= {ProjectStatus.OPERATING}
    assert PROJECT_STATUS_TRANSITIONS[ProjectStatus.DELIVERY_COMPLETED] == frozenset(
        {ProjectStatus.CLOSED}
    )


def test_terminal_states_have_no_outgoing_transitions():
    assert PROJECT_STATUS_TRANSITIONS[ProjectStatus.ENDED] == frozenset()
    assert PROJECT_STATUS_TRANSITIONS[ProjectStatus.CLOSED] == frozenset()


def test_legacy_entry_status_transitions_are_closed():
    assert OPEN_PROJECT_STATUS_TRANSITIONS == {}
    assert not is_open_project_status_transition(ProjectStatus.WAITING_TRIAL, ProjectStatus.TRIAL)
    assert not is_open_project_status_transition(ProjectStatus.WAITING_TRIAL, ProjectStatus.VOIDED)


def test_retired_v1_manual_transitions_are_closed():
    assert ProjectStatus.SETTLING not in PROJECT_STATUS_TRANSITIONS
    assert PROJECT_STATUS_TRANSITIONS[ProjectStatus.CLOSED] == frozenset()
    assert not is_open_project_status_transition(ProjectStatus.SETTLING, ProjectStatus.CLOSED)
