"""薪资计算、复核和结果的用例、事务与跨模块公开服务。"""

from .use_cases.cost_grade_rates import cost_grade_rates, monthly_cost_rates, set_cost_grade_rate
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
    position_cost_import_receipt,
    prepare_position_cost_import,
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
    resolve_position_costs,
)

__all__ = [
    "cost_grade_rates",
    "monthly_cost_rates",
    "set_cost_grade_rate",
    "import_position_cost_csv",
    "parse_position_cost_csv",
    "resolve_position_cost",
    "resolve_position_costs",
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
    "position_cost_import_receipt",
    "prepare_position_cost_import",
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


def approved_pay_facts(person_ids, months):
    """项目分摊使用的核定工资端口。岗位成本不是应发工资，不以零替代缺数。"""
    return {"status": "NOT_AVAILABLE", "monthly": {}, "daily": {}}


__all__ += ["approved_pay_facts"]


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


def parse_training_subsidy_days(value, *, maximum=2, decimal_places=1):
    from .use_cases.training_subsidy import training_days

    return training_days(value, maximum=maximum, decimal_places=decimal_places)


def record_training_subsidy(candidate_id, *, basis, days, actor_id, reason="", maximum=2):
    from .use_cases.training_subsidy import PayableAlreadyUsed
    from .use_cases.training_subsidy import record_training_subsidy as record

    try:
        record(
            candidate_id, basis=basis, days=days, actor_id=actor_id, reason=reason, maximum=maximum
        )
    except PayableAlreadyUsed:
        return False
    return True


def read_training_subsidies(candidate_ids, *, include_amount):
    from .use_cases.training_subsidy import read_training_subsidies as read

    return read(candidate_ids, include_amount=include_amount)


from .use_cases.december_cost_rates import (  # noqa: E402
    december_cost_labels,
    december_cost_rates,
    publish_december_cost_rates,
)

__all__ += ["december_cost_labels", "december_cost_rates", "publish_december_cost_rates"]

from .cli import (  # noqa: E402
    cli_operations as cli_operations,
)
from .cli import (  # noqa: E402
    cli_read as cli_read,
)
from .cli import (  # noqa: E402
    cli_sensitive_authorize_plan as cli_sensitive_authorize_plan,
)
from .cli import (  # noqa: E402
    cli_sensitive_execute as cli_sensitive_execute,
)
from .cli import (  # noqa: E402
    cli_sensitive_prepare as cli_sensitive_prepare,
)
from .cli import (  # noqa: E402
    cli_sensitive_preview as cli_sensitive_preview,
)
from .cli import (  # noqa: E402
    cli_sensitive_result as cli_sensitive_result,
)
from .cli import (  # noqa: E402
    cli_upload_command as cli_upload_command,
)
from .cli import (  # noqa: E402
    cli_upload_command_result as cli_upload_command_result,
)
from .cli import (  # noqa: E402
    cli_upload_command_with_reference as cli_upload_command_with_reference,
)
from .cli import (  # noqa: E402
    cli_upload_result_from_reference as cli_upload_result_from_reference,
)
from .cli import (  # noqa: E402
    cli_write as cli_write,
)
from .cli import (  # noqa: E402
    cli_write_result as cli_write_result,
)

__all__ += [
    "cli_operations",
    "cli_read",
    "cli_write",
    "cli_write_result",
    "cli_upload_command",
    "cli_upload_command_result",
    "cli_upload_command_with_reference",
    "cli_upload_result_from_reference",
    "cli_sensitive_preview",
    "cli_sensitive_authorize_plan",
    "cli_sensitive_prepare",
    "cli_sensitive_execute",
    "cli_sensitive_result",
]
