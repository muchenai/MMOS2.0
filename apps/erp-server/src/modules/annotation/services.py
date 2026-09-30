"""标注项目全流程的用例、事务、权限校验和跨模块公开服务。"""

from .use_cases.access import capabilities
from .use_cases.application_candidates import application_candidates
from .use_cases.applications import (
    application_detail,
    applications,
    claim_requirement,
    direct_initiate_application,
    force_withdraw_application,
    review_application,
    save_application,
    submit_application,
    withdraw_application,
)
from .use_cases.catalog import (
    available_requirements,
    customers,
    options,
    requirement_detail,
    requirements,
    save_customer,
    save_requirement,
    submit_requirement,
)
from .use_cases.creation import create_project
from .use_cases.overview import project_overview, project_overview_summary
from .use_cases.preflight import permission_conversion_blockers, project_v1_preflight
from .use_cases.projects import (
    project_detail,
    project_filter_options,
    project_history,
    projects,
    reassign_project,
    update_project,
    void_project,
)
from .use_cases.trial_dispatch import (
    complete_trial_resource_dispatch,
    fail_trial_resource_dispatch,
    prepare_trial_resource_dispatch,
    recoverable_trial_resource_dispatches,
)
from .use_cases.trial_external_results import (
    apply_external_recommendation_result,
    apply_external_secondment_result,
)
from .use_cases.trial_recommendations import (
    apply_recommendation_result,
    create_recommendation_request,
)
from .use_cases.trial_recruitment import create_trial_recruitment_request
from .use_cases.trial_secondments import apply_secondment_result, create_secondment_request
from .use_cases.trials import (
    complete_trial_retrospective,
    correct_trial_result,
    record_trial_result,
    start_trial_retrospective,
    trial_detail,
    trials,
)

__all__ = [
    "permission_conversion_blockers",
    "capabilities",
    "customers",
    "options",
    "requirement_detail",
    "requirements",
    "save_customer",
    "save_requirement",
    "submit_requirement",
    "available_requirements",
    "create_project",
    "claim_requirement",
    "application_detail",
    "direct_initiate_application",
    "applications",
    "application_candidates",
    "save_application",
    "submit_application",
    "withdraw_application",
    "force_withdraw_application",
    "review_application",
    "project_detail",
    "project_filter_options",
    "project_history",
    "projects",
    "project_overview_summary",
    "project_overview",
    "reassign_project",
    "update_project",
    "void_project",
    "trial_detail",
    "trials",
    "record_trial_result",
    "start_trial_retrospective",
    "complete_trial_retrospective",
    "correct_trial_result",
    "create_recommendation_request",
    "apply_recommendation_result",
    "prepare_trial_resource_dispatch",
    "complete_trial_resource_dispatch",
    "fail_trial_resource_dispatch",
    "recoverable_trial_resource_dispatches",
    "apply_external_recommendation_result",
    "apply_external_secondment_result",
    "create_secondment_request",
    "apply_secondment_result",
    "create_trial_recruitment_request",
    "project_v1_preflight",
]
