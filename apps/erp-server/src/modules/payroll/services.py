"""薪资计算、复核和结果的用例、事务与跨模块公开服务。"""

from .use_cases.position_cost_commands import (
    apply_position_cost_batch,
    fail_position_cost_finalization,
    get_position_cost_change,
    position_cost_batch_change_ids,
    position_cost_changes_pending_finalization,
    position_cost_finalization_batch,
    preview_position_cost_batch,
    retry_position_cost_change_recalculation,
    set_position_cost_change_recalculation,
)
from .use_cases.position_cost_import_files import (
    import_position_costs,
    list_position_cost_import_archives,
    position_cost_import_file_access,
    upload_position_cost_import_file,
)
from .use_cases.position_cost_maintenance import (
    can_manage_position_costs,
    create_position_cost,
    current_position_cost_summary,
    list_position_cost_changes,
    list_position_costs,
    position_cost_capabilities,
    position_cost_options,
)
from .use_cases.position_cost_mapping import (
    apply_position_cost_mapping,
    finish_position_cost_mapping_intent,
    pending_position_cost_mapping_intents,
    position_cost_mapping_intent,
    preview_position_cost_mapping,
    record_position_cost_mapping_failure,
    retry_position_cost_identity_job,
    retry_position_cost_mapping_finalization,
)
from .use_cases.position_costs import (
    import_position_cost_csv,
    parse_position_cost_csv,
    resolve_position_cost,
)

__all__ = [
    "import_position_cost_csv",
    "parse_position_cost_csv",
    "resolve_position_cost",
    "apply_position_cost_mapping",
    "preview_position_cost_mapping",
    "position_cost_mapping_intent",
    "record_position_cost_mapping_failure",
    "retry_position_cost_mapping_finalization",
    "retry_position_cost_identity_job",
    "finish_position_cost_mapping_intent",
    "pending_position_cost_mapping_intents",
    "can_manage_position_costs",
    "create_position_cost",
    "import_position_costs",
    "list_position_cost_import_archives",
    "position_cost_import_file_access",
    "upload_position_cost_import_file",
    "list_position_costs",
    "position_cost_options",
    "current_position_cost_summary",
    "list_position_cost_changes",
    "position_cost_capabilities",
    "preview_position_cost_batch",
    "apply_position_cost_batch",
    "fail_position_cost_finalization",
    "get_position_cost_change",
    "position_cost_finalization_batch",
    "retry_position_cost_change_recalculation",
    "position_cost_changes_pending_finalization",
    "set_position_cost_change_recalculation",
    "position_cost_batch_change_ids",
]


def position_cost_reminder_company_scope(actor):
    """Return current cost-maintenance ownership for safe reminder routing."""
    from django.core.exceptions import PermissionDenied

    from .use_cases.position_cost_access import authorize

    for code in ("payroll.change_position_costs", "payroll.create_position_costs"):
        try:
            _, company_id = authorize(actor, "payroll.view_position_costs", code)
            from .use_cases.position_cost_projection import require_cost_input

            require_cost_input(
                actor,
                ("effective_month", "daily_cost")
                if code == "payroll.change_position_costs"
                else ("position_name", "effective_month", "daily_cost"),
            )
            return {"allowed": True, "company_id": company_id}
        except PermissionDenied:
            continue
    return {"allowed": False, "company_id": None}


__all__ += ["position_cost_reminder_company_scope"]
