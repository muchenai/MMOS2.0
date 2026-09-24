"""HR 公开用例入口；事务由内部用例持有。"""

from .use_cases.assignment import apply_assignment_approval
from .use_cases.assignment_summary import organization_assignment_summary
from .use_cases.lifecycle import apply_lifecycle_approval
from .use_cases.organization_import import import_primary_assignments
from .use_cases.people import import_directory_people, people_page, save_person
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

__all__ = [
    "apply_assignment_approval",
    "organization_assignment_summary",
    "apply_lifecycle_approval",
    "apply_probation_approval",
    "import_directory_people",
    "import_primary_assignments",
    "people_page",
    "save_person",
    "create_trial_recruitment",
    "confirm_trial_recruitment_person",
    "confirm_external_trial_recruitment_person",
    "prepare_trial_recruitment_dispatch",
    "complete_trial_recruitment_dispatch",
    "fail_trial_recruitment_dispatch",
    "recoverable_trial_recruitment_dispatches",
]
