"""HR 公开用例入口；事务由内部用例持有。"""

from .lifecycle_policy import resignation_effective_at
from .use_cases.approval_changes import (
    apply_approval_change,
    due_approval_event_ids,
    hold_unprocessable_approval_change,
    reconcile_revoked_approval,
    resume_approval_change,
    stage_approval_change,
)
from .use_cases.assignment import (
    apply_assignment_approval,
    change_primary_assignment,
)
from .use_cases.assignment_preview import preview_assignment
from .use_cases.assignment_submission import submit_assignment
from .use_cases.company_assignment_queries import (
    assignment_history,
    assignment_options,
)
from .use_cases.company_backfill import (
    backfill_company_ownership,
    company_backfill_inventory,
    lock_company_backfill,
)
from .use_cases.directory_person import import_directory_person
from .use_cases.display_names import person_display_names
from .use_cases.employment_sync import (
    apply_directory_employment_states,
    require_employment_sync_admin,
)
from .use_cases.execution_recruitment import (
    create_execution_recruitment,
    execution_recruitment_demands,
    retry_execution_recruitment,
)
from .use_cases.historical_person import apply_historical_person, preview_historical_person
from .use_cases.lifecycle import apply_lifecycle_approval
from .use_cases.operating_positions import operating_position_projection
from .use_cases.people import import_directory_people, save_person
from .use_cases.people_queries import historical_person_check, people_page, people_projection
from .use_cases.personnel_queries import (
    person_detail,
    personnel_change_detail,
    personnel_change_references,
    personnel_change_status_projection,
    personnel_changes_page,
)
from .use_cases.probation import apply_probation_approval
from .use_cases.trial_recruitment import (
    confirm_trial_recruitment_person,
    create_trial_recruitment,
)
from .use_cases.trial_recruitment_dispatch import (
    complete_trial_recruitment_dispatch,
    fail_trial_recruitment_dispatch,
    prepare_trial_recruitment_dispatch,
    recoverable_trial_recruitment_dispatches,
)
from .use_cases.trial_recruitment_external import (
    confirm_external_trial_recruitment_person,
)
from .use_cases.work_locations import (
    apply_approved_work_location_change,
    apply_onboarding_work_location,
    onboarding_work_location,
    person_onboarding_work_locations,
    prepare_person_work_location,
    save_onboarding_work_location,
)

__all__ = [
    "apply_directory_employment_states",
    "require_employment_sync_admin",
    "person_detail",
    "personnel_change_detail",
    "personnel_change_references",
    "personnel_change_status_projection",
    "personnel_changes_page",
    "apply_approval_change",
    "due_approval_event_ids",
    "hold_unprocessable_approval_change",
    "reconcile_revoked_approval",
    "resume_approval_change",
    "stage_approval_change",
    "resignation_effective_at",
    "import_directory_person",
    "preview_assignment",
    "submit_assignment",
    "backfill_company_ownership",
    "company_backfill_inventory",
    "lock_company_backfill",
    "person_display_names",
    "apply_assignment_approval",
    "assignment_history",
    "assignment_options",
    "change_primary_assignment",
    "apply_lifecycle_approval",
    "apply_probation_approval",
    "import_directory_people",
    "apply_historical_person",
    "historical_person_check",
    "preview_historical_person",
    "people_page",
    "people_projection",
    "save_person",
    "create_trial_recruitment",
    "confirm_trial_recruitment_person",
    "confirm_external_trial_recruitment_person",
    "prepare_trial_recruitment_dispatch",
    "complete_trial_recruitment_dispatch",
    "fail_trial_recruitment_dispatch",
    "recoverable_trial_recruitment_dispatches",
    "create_execution_recruitment",
    "execution_recruitment_demands",
    "retry_execution_recruitment",
]

from .use_cases.group_audience import group_department_staff, group_people, group_person_options

__all__ += ["group_people", "group_department_staff", "group_person_options"]


__all__ += ["operating_position_projection"]

__all__ += [
    "assign_recruitment_requests",
    "end_recruitment_request",
    "recruitment_end_reason",
    "recruitment_manager_eligible",
    "recruitment_request_detail",
    "recruitment_request_options",
    "recruitment_requests_page",
    "recruitment_task_scope",
    "resubmit_recruitment_request",
    "retry_recruitment_request",
    "review_recruitment_request",
    "submit_recruitment_request",
    "dispatch_recruitment_delivery",
    "recover_recruitment_deliveries",
    "schedule_recruitment_delivery",
    "expire_recruitment_requests",
]


def dispatch_recruitment_delivery(job_id):
    from .use_cases.recruitment_delivery import dispatch_recruitment_delivery as dispatch

    return dispatch(job_id)


def import_recruitment_history(*args, **kwargs):
    from .use_cases.recruitment_import import import_recruitment_history as execute

    return execute(*args, **kwargs)


__all__ += ["import_recruitment_history"]


def recover_recruitment_deliveries():
    from .use_cases.recruitment_delivery import recover_recruitment_deliveries as recover

    return recover()


def schedule_recruitment_delivery(job_id):
    from .use_cases.recruitment_delivery import schedule_recruitment_delivery as schedule

    return schedule(job_id)


def expire_recruitment_requests():
    from .models import RecruitmentRequest

    count = 0
    for row in RecruitmentRequest.objects.exclude(status="ENDED").iterator():
        ended = end_recruitment_request(row)
        count += ended.status == "ENDED"
    return count


def assign_recruitment_requests(*args, **kwargs):
    from .use_cases.recruitment_requests import assign_recruitment_requests as execute

    return execute(*args, **kwargs)


def end_recruitment_request(*args, **kwargs):
    from .use_cases.recruitment_requests import end_recruitment_request as execute

    return execute(*args, **kwargs)


def recruitment_end_reason(*args, **kwargs):
    from .use_cases.recruitment_requests import recruitment_end_reason as execute

    return execute(*args, **kwargs)


def recruitment_manager_eligible(*args, **kwargs):
    from .use_cases.recruitment_requests import recruitment_manager_eligible as execute

    return execute(*args, **kwargs)


def recruitment_manager_eligibilities(*args, **kwargs):
    from .use_cases.recruitment_requests import recruitment_manager_eligibilities as execute

    return execute(*args, **kwargs)


def recruitment_request_detail(*args, **kwargs):
    from .use_cases.recruitment_requests import recruitment_request_detail as execute

    return execute(*args, **kwargs)


def recruitment_request_options(*args, **kwargs):
    from .use_cases.recruitment_requests import recruitment_request_options as execute

    return execute(*args, **kwargs)


def recruitment_requests_page(*args, **kwargs):
    from .use_cases.recruitment_requests import recruitment_requests_page as execute

    return execute(*args, **kwargs)


def recruitment_task_scope(*args, **kwargs):
    from .use_cases.recruitment_requests import recruitment_task_scope as execute

    return execute(*args, **kwargs)


def resubmit_recruitment_request(*args, **kwargs):
    from .use_cases.recruitment_requests import resubmit_recruitment_request as execute

    return execute(*args, **kwargs)


def retry_recruitment_request(*args, **kwargs):
    from .use_cases.recruitment_requests import retry_recruitment_request as execute

    return execute(*args, **kwargs)


def review_recruitment_request(*args, **kwargs):
    from .use_cases.recruitment_requests import review_recruitment_request as execute

    return execute(*args, **kwargs)


def submit_recruitment_request(*args, **kwargs):
    from .use_cases.recruitment_requests import submit_recruitment_request as execute

    return execute(*args, **kwargs)


__all__ += [
    "prepare_person_work_location",
    "apply_approved_work_location_change",
    "apply_onboarding_work_location",
    "onboarding_work_location",
    "person_onboarding_work_locations",
    "save_onboarding_work_location",
]


def candidate_sample_confirmations(actor):
    from .use_cases.candidate_sample_supplement import candidate_sample_confirmations as execute

    return execute(actor)


def confirm_candidate_samples(actor, source_ids, *, recruitment_number=None):
    from .use_cases.candidate_sample_supplement import confirm_candidate_samples as execute

    return execute(actor, source_ids, recruitment_number=recruitment_number)


def supplement_candidate_copy(actor, records, *, criteria, apply=False):
    from .use_cases.candidate_copy_supplement import supplement_candidate_copy as execute

    return execute(actor, records, criteria=criteria, apply=apply)


def supplement_candidate_copy_by_dates(actor, records, *, arrival_from, arrival_through, apply):
    from .use_cases.candidate_intake import CandidateSupplementCriteria

    criteria = CandidateSupplementCriteria(
        arrival_from=arrival_from, arrival_through=arrival_through
    )
    return supplement_candidate_copy(actor, records, criteria=criteria, apply=apply)


def record_local_training_pass(actor, candidate_id, *, day, **assessment):
    from .use_cases.candidate_training import record_local_training_pass as execute

    return execute(actor, candidate_id, day=day, **assessment)


def record_local_account_result(actor, onboarding_id, *, account_id, activated=False):
    from .use_cases.local_onboarding_account import record_local_account_result as execute

    return execute(actor, onboarding_id, account_id=account_id, activated=activated)


def list_local_onboarding_accounts(actor):
    from .use_cases.local_onboarding_account import list_local_onboarding_accounts as execute

    return execute(actor)


def list_local_onboarding_contracts(actor):
    from .use_cases.local_onboarding_account import list_local_onboarding_contracts as execute

    return execute(actor)


def register_local_onboarding_person(actor, onboarding_id, payload):
    from .use_cases.local_onboarding_account import register_local_onboarding_person as execute

    return execute(actor, onboarding_id, payload)


def simulate_local_onboarding_account(actor, onboarding_id, *, stage):
    from .use_cases.local_onboarding_account import simulate_local_onboarding_account as execute

    return execute(actor, onboarding_id, stage=stage)


def local_training_candidates(actor):
    from .use_cases.candidate_training import local_training_candidates as execute

    return execute(actor)


def verify_local_recruitment_number(actor, candidate_id, *, recruitment_number=None):
    from .use_cases.candidate_training import verify_local_recruitment_number as execute

    return execute(actor, candidate_id, recruitment_number=recruitment_number)


def simulate_local_contract_receipt(actor, onboarding_id, *, signed):
    from .use_cases.local_onboarding_account import simulate_local_contract_receipt as execute

    return execute(actor, onboarding_id, signed=signed)


def simulate_local_contract_launch(actor, onboarding_id, *, action):
    from .use_cases.local_onboarding_account import simulate_local_contract_launch as execute

    return execute(actor, onboarding_id, action=action)
