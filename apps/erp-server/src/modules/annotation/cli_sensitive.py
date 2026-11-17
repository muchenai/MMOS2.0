"""Fixed sensitive operations, delegated exclusively to public domain services."""

import hashlib

from ninja import Schema
from pydantic import create_model

from erp_server.business import PositiveId, StrictSchema
from erp_server.command_contracts import OperationSpec

from . import acceptance_schemas as acceptance
from . import schemas
from .cli_schemas import (
    CliAcceptanceOut,
    CliApplicationOut,
    CliBillingRequestOut,
    CliRequirementOut,
    CliTrialOut,
)
from .cli_writes import _input
from .delivery_schemas import DeliveryAction, DeliveryActionResult
from .schemas import RequirementUnpublish

RequirementUnpublishInput = _input(
    "RequirementUnpublishInput", RequirementUnpublish, ("version", "reason")
)


def _base_operations():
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


# Explicit input field lists keep new browser fields outside the CLI contract.
INPUTS = {
    "application.direct-initiate": _input(
        "CliDirectInitiate", schemas.ApplicationAction, ("version",)
    ),
    "project.reassign": _input(
        "CliReassign", schemas.ReassignInput, ("version", "pm_id", "reason")
    ),
    "project.void": _input("CliVoid", schemas.VoidInput, ("version", "reason")),
    "trial.result": _input(
        "CliTrialResult",
        schemas.TrialResultInput,
        (
            "version",
            "result",
            "failure_reason",
            "responsibility",
            "retrospective_content",
            "lessons_learned",
            "improvement_actions",
            "material_url",
        ),
    ),
    "acceptance.confirm": _input(
        "CliAcceptanceConfirm",
        acceptance.AcceptanceConfirm,
        ("version", "evidence_url", "confirmed_on", "reason"),
    ),
    "acceptance.customer-return": _input(
        "CliAcceptanceCustomerReturn", acceptance.AcceptanceConfirm, ("version", "reason")
    ),
    "acceptance.void": _input(
        "CliAcceptanceVoid", acceptance.AcceptanceVoid, ("version", "reason")
    ),
    "settlement.billing-request.complete-zero": _input(
        "CliZeroComplete", acceptance.AcceptanceZeroComplete, ("reason",)
    ),
}
# Trial input names the trial row explicitly, matching the domain result endpoint.
_trial_fields = INPUTS["trial.result"].model_fields
INPUTS["trial.result"] = create_model(
    "CliTrialResult",
    __base__=StrictSchema,
    trial_id=(PositiveId, ...),
    **{name: (field.annotation, field) for name, field in _trial_fields.items() if name != "id"},
)
DELIVERY_FIELDS = {
    "establish": ("internal_approval_url", "customer_confirmation_url"),
    "start": (),
    "final-review": ("scope_complete",),
    "reopen": (),
    "settle": (),
    "close": ("archive_url",),
    "update-plan": ("project_plan",),
    "pause": (),
    "resume": (),
    "confirm-operating": (),
    "stage-deliver": (),
    "final-deliver": (),
}
for action, fields in DELIVERY_FIELDS.items():
    INPUTS["project.delivery." + action] = _input(
        "CliDelivery" + action.title().replace("-", ""),
        DeliveryAction,
        ("version", "reason", *fields),
    )


class CliProjectMutationOut(Schema):
    project_id: int
    status: str
    version: int
    effective_actions: list[str] = []


class CliDeliveryOut(DeliveryActionResult):
    notification_status: str = "NOT_APPLICABLE"


def operations():
    specs = list(_base_operations())
    outputs = {
        "application": CliApplicationOut,
        "trial": CliTrialOut,
        "acceptance": CliAcceptanceOut,
        "settlement": CliBillingRequestOut,
        "project": CliProjectMutationOut,
    }
    for command, schema in INPUTS.items():
        delivery = command.startswith("project.delivery.")
        retired = command == "settlement.billing-request.complete-zero"
        disabled = retired or command in {
            "project.delivery.stage-deliver",
            "project.delivery.final-deliver",
        }
        mapped = delivery or command == "trial.result"
        specs.append(
            OperationSpec(
                command,
                tuple(command.split(".")),
                command.replace(".", ":"),
                schema,
                CliDeliveryOut if delivery else outputs[command.split(".")[0]],
                "POST /api/v1/annotation-projects/projects/{project_id}/delivery-action"
                if delivery
                else "POST /api/v1/annotation-projects/"
                + {
                    "application.direct-initiate": "applications/{application_id}/direct-initiate",
                    "project.reassign": "projects/{project_id}/reassign",
                    "project.void": "projects/{project_id}/void",
                    "trial.result": "trials/{trial_id}/result",
                    "acceptance.confirm": "acceptances/{acceptance_id}/confirm",
                    "acceptance.customer-return": "acceptances/{acceptance_id}/confirm",
                    "acceptance.void": "acceptances/{acceptance_id}/void",
                    "settlement.billing-request.complete-zero": (
                        "billing-requests/{request_id}/complete-zero"
                    ),
                }[command],
                risk="write",
                idempotency_mode="required",
                confirmation_mode="session",
                idempotency_key_schema=specs[0].idempotency_key_schema,
                availability="not_enabled" if disabled else "available",
                reason_code="BILLING_APPLICATION_REQUIRED"
                if retired
                else ("DELIVERY_APPROVAL_REQUIRED" if disabled else None),
                reason="请通过 PMO 开票申请办理"
                if retired
                else ("阶段和最终交付请使用ERP审批流程" if disabled else None),
                domain_idempotency_parameter="idempotency_key" if mapped else None,
                domain_idempotency_mapping="sha256(command_id + ':' + outer_key)"
                if mapped
                else "identity",
            )
        )
    return tuple(specs)


def canonical(command_id, params):
    data = dict(params)
    if command_id.startswith("project.delivery."):
        data["action"] = command_id.rsplit(".", 1)[1].replace("-", "_").upper()
        normalized = DeliveryAction.model_validate(
            {k: v for k, v in data.items() if k not in {"id", "trial_id"}}
        )
        data.update(normalized.model_dump(mode="json", exclude={"idempotency_key"}))
    elif command_id in {"acceptance.confirm", "acceptance.customer-return"}:
        data["accepted"] = command_id == "acceptance.confirm"
        normalized = acceptance.AcceptanceConfirm.model_validate(
            {k: v for k, v in data.items() if k not in {"id", "trial_id"}}
        )
        data.update(normalized.model_dump(mode="json"))
    elif command_id == "trial.result":
        normalized = schemas.TrialResultInput.model_validate(
            {k: v for k, v in data.items() if k not in {"id", "trial_id"}}
        )
        data.update(normalized.model_dump(mode="json", exclude={"idempotency_key"}))
    return data


def preview(actor, command_id, params, *, lock=False):
    from .cli_finance import INPUTS

    if command_id in INPUTS:
        from .use_cases.cli_finance_preview import preview as finance_preview

        return finance_preview(actor, command_id, params, lock=lock)
    from .use_cases.cli_sensitive_preview import domain_preview, unpublish_preview

    if command_id == "requirement.unpublish":
        return unpublish_preview(actor, params, lock=lock)
    from ninja.errors import HttpError
    from pydantic import ValidationError

    try:
        normalized = canonical(command_id, params)
    except ValidationError:
        raise HttpError(422, "字段值不合法") from None
    return domain_preview(actor, command_id, normalized, lock=lock)


def prepare(actor, command_id, params):
    from .cli_finance import INPUTS

    if command_id in INPUTS:
        from .cli_finance import prepare as finance_prepare

        return finance_prepare(actor, command_id, params)
    return None


def execute(actor, command_id, params, *, key, prepared):
    from .cli_finance import INPUTS

    if command_id in INPUTS:
        from .cli_finance import execute_prepared

        return execute_prepared(actor, command_id, params, key=key, prepared=prepared)
    from erp_server.cli import CliError

    from . import services

    if command_id in {"project.delivery.stage-deliver", "project.delivery.final-deliver"}:
        raise CliError("COMMAND_NOT_ENABLED", 409)

    data = dict(params)
    object_id = data.pop("trial_id" if command_id == "trial.result" else "id")
    if command_id == "requirement.unpublish":
        services.unpublish_requirement(actor, object_id, RequirementUnpublish.model_validate(data))
    else:
        if command_id.startswith("project.delivery.") or command_id == "trial.result":
            data["idempotency_key"] = hashlib.sha256((command_id + ":" + key).encode()).hexdigest()
        service = (
            "project_delivery_action"
            if command_id.startswith("project.delivery.")
            else {
                "application.direct-initiate": "direct_initiate_application",
                "project.reassign": "reassign_project",
                "project.void": "void_project",
                "trial.result": "record_trial_result",
                "acceptance.confirm": "acceptance_confirm",
                "acceptance.customer-return": "acceptance_confirm",
                "acceptance.void": "acceptance_void",
                "settlement.billing-request.complete-zero": "complete_zero_request",
            }[command_id]
        )
        getattr(services, service)(actor, object_id, data)
    reference = {"id": object_id}
    if command_id in {"project.delivery.pause", "project.delivery.resume"}:
        from .models import ProjectFlowCommand, ProjectFlowEvent

        command = ProjectFlowCommand.objects.filter(
            project_id=object_id, actor=actor, operation="MAINTENANCE", key=data["idempotency_key"]
        ).first()
        if command:
            maintenance_id = (
                ProjectFlowEvent.objects.filter(
                    project_id=object_id,
                    kind="MAINTENANCE",
                    source_key=f"maintenance-command:{command.pk}",
                )
                .values_list("pk", flat=True)
                .get()
            )
            reference["notification_event_id"] = (
                ProjectFlowEvent.objects.filter(
                    project_id=object_id,
                    kind="MAINTENANCE_NOTICE",
                    source_key=f"maintenance-notice:{maintenance_id}",
                )
                .values_list("pk", flat=True)
                .get()
            )
    return reference, result(actor, command_id, reference)


def authorize_plan(actor, command_id, params, bindings, impact):
    from .cli_finance import INPUTS

    if command_id in INPUTS:
        from .use_cases.cli_finance_preview import authorize_plan as authorize_finance

        return authorize_finance(actor, command_id, params, impact)
    return result(actor, command_id, bindings["result_reference"])


def result(actor, command_id, reference):
    from .cli_finance import INPUTS

    if command_id in INPUTS:
        from .cli_finance import result as finance_result

        return finance_result(actor, command_id, reference)
    from django.shortcuts import get_object_or_404

    from . import services
    from .models import AcceptanceBillingRequest, ProjectTrial
    from .use_cases.acceptance_billing import billing_request_out
    from .use_cases.access import project_for_actor
    from .use_cases.delivery import _delivery_result
    from .use_cases.project_read_authorization import ProjectReadAuthorization
    from .use_cases.settlement_access import require_operation

    object_id = reference["id"]
    if command_id == "trial.result":
        trial = get_object_or_404(ProjectTrial, pk=object_id)
        return services.trial_detail(actor, trial.project_id)
    if command_id.startswith("project.delivery."):
        project = project_for_actor(actor, object_id)
        output = _delivery_result(actor, project)
        from .models import ProjectFlowEvent

        event = ProjectFlowEvent.objects.filter(
            pk=reference.get("notification_event_id"),
            project=project,
            kind="MAINTENANCE_NOTICE",
            payload__action=command_id.rsplit(".", 1)[1].upper(),
        ).first()
        output["notification_status"] = event.status if event else "NOT_APPLICABLE"
        return output
    if command_id.startswith("project."):
        from .cli import with_effective_actions

        row = services.project_detail(actor, object_id)
        return with_effective_actions("project", row)
    if command_id == "settlement.billing-request.complete-zero":
        row = get_object_or_404(
            AcceptanceBillingRequest.objects.select_related("batch", "project", "customer"),
            pk=object_id,
        )
        project = project_for_actor(actor, row.project_id)
        require_operation(actor, project, "annotation.view_settlement_invoice")
        return billing_request_out(row, actor, authorization=ProjectReadAuthorization(actor))
    return services.cli_write_result(actor, command_id, reference)
