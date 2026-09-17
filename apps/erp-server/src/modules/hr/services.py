"""HR 公开用例入口；事务由内部用例持有。"""

from .use_cases.assignment import apply_assignment_approval
from .use_cases.lifecycle import apply_lifecycle_approval
from .use_cases.people import people_page, save_person
from .use_cases.probation import apply_probation_approval

__all__ = [
    "apply_assignment_approval",
    "apply_lifecycle_approval",
    "apply_probation_approval",
    "people_page",
    "save_person",
]
