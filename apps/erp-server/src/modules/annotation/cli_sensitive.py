"""Fixed sensitive operations, delegated exclusively to public domain services."""

from erp_server.command_contracts import OperationSpec

from .cli_schemas import CliRequirementOut
from .cli_writes import _input
from .schemas import RequirementUnpublish

RequirementUnpublishInput = _input(
    "RequirementUnpublishInput", RequirementUnpublish, ("version", "reason")
)


def operations():
    return (
        OperationSpec(
            "requirement.unpublish",
            ("requirement", "unpublish"),
            "requirement:unpublish",
            RequirementUnpublishInput,
            CliRequirementOut,
            "POST /api/v1/annotation-projects/requirements/{requirement_id}/unpublish",
            risk="write",
            idempotency_mode="required",
            confirmation_mode="session",
            idempotency_key_schema={
                "type": "string",
                "pattern": r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$",
                "minLength": 1,
                "maxLength": 128,
            },
        ),
    )


def preview(actor, command_id, params, *, lock=False):
    from .use_cases.cli_sensitive_preview import unpublish_preview

    if command_id != "requirement.unpublish":
        raise ValueError("Unknown sensitive operation")
    return unpublish_preview(actor, params, lock=lock)


def prepare(actor, command_id, params):
    return None


def execute(actor, command_id, params, *, key, prepared):
    from . import services

    if command_id != "requirement.unpublish":
        raise ValueError("Unknown sensitive operation")
    result = services.unpublish_requirement(
        actor,
        params["id"],
        RequirementUnpublish.model_validate({name: params[name] for name in ("version", "reason")}),
    )
    from .cli import with_effective_actions

    return {"id": params["id"]}, with_effective_actions("requirement", result)


def result(actor, command_id, reference):
    from . import services

    return services.cli_write_result(actor, command_id, reference)
