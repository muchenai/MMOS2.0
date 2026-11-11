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
    "prepare_person_work_location",
    "apply_approved_work_location_change",
    "apply_onboarding_work_location",
    "onboarding_work_location",
    "person_onboarding_work_locations",
    "save_onboarding_work_location",
]
