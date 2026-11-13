"""Read-only demand facts, with the domain's structure-before-row lock order."""

from django.shortcuts import get_object_or_404

from erp_server.command_contracts import SensitivePreview
from modules.iam.services import business_permissions_enabled, require_business_permission
from modules.organization.services import lock_structure_mutation

from ..models import ProjectRequirement
from .access import require_pmo
from .requirement_lifecycle import validate_unpublish


def unpublish_preview(actor, params, *, lock=False):
    if lock:
        lock_structure_mutation()
    if business_permissions_enabled():
        require_business_permission(actor, "annotation.view_all_requirements")
        require_business_permission(actor, "annotation.edit_requirement")
    else:
        require_pmo(actor)
    query = ProjectRequirement.objects
    if lock:
        query = query.select_for_update()
    row = get_object_or_404(query, pk=params["id"], is_legacy=False)
    canonical = dict(params)
    validate_unpublish(row, canonical)
    claims = list(
        row.initiation_requests.order_by("pk").values("id", "version", "status", "project_id")
    )
    bindings = {
        "result_reference": {"id": row.pk},
        "id": row.pk,
        "version": row.version,
        "status": row.status,
        "flow_revision": row.flow_revision,
        "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        "claims": claims,
    }
    return SensitivePreview(
        canonical,
        bindings,
        {
            "id": row.pk,
            "name": row.name,
            "action": "requirement.unpublish",
            "from_status": row.status,
            "to_status": "OFFLINE",
            "reason": canonical["reason"],
        },
    )


def _facts(rows, *fields):
    """Stable JSON primitives, with explicit field lists at every call site."""
    import json

    from django.core.serializers.json import DjangoJSONEncoder

    fields = tuple("pk" if field == "id" else field for field in fields)
    return json.loads(json.dumps(list(rows.order_by("pk").values(*fields)), cls=DjangoJSONEncoder))


def _project_facts(project):
    return {
        key: getattr(project, key)
        for key in (
            "project_id",
            "version",
            "status",
            "flow_revision",
            "commercial_workflow_version",
            "pm_id",
            "customer_id",
            "project_type",
            "parent_id",
            "is_legacy",
        )
    }


def _commercial_facts(project):
    from ..models import (
        AcceptanceBatch,
        ProjectQuote,
        QuotationAdjustment,
        QuotationAdjustmentResolution,
    )
    from ..models.settlement import (
        InvoiceAllocation,
        ReceiptAllocation,
        SettlementReceipt,
        SettlementReceivable,
    )

    facts = {
        "batches": _facts(
            AcceptanceBatch.objects.filter(project=project),
            "id",
            "version",
            "status",
            "amount",
            "is_final",
            "workflow_version",
            "effective_at",
        ),
        "adjustments": _facts(QuotationAdjustment.objects.filter(project=project), "id", "status"),
        "adjustment_resolutions": _facts(
            QuotationAdjustmentResolution.objects.filter(adjustment__project=project),
            "id",
            "amount",
            "method",
            "receipt_id",
            "target_receipt_id",
        ),
        "quotes": _facts(
            ProjectQuote.objects.filter(project=project), "id", "version", "status", "project_plan"
        ),
        "invoice_allocations": _facts(
            InvoiceAllocation.objects.filter(batch__project=project),
            "id",
            "amount",
            "batch_id",
            "invoice_id",
            "invoice__status",
            "invoice__version",
            "invoice__amount",
        ),
        "receivables": _facts(SettlementReceivable.objects.filter(project=project), "id", "amount"),
        "receipts": _facts(
            SettlementReceipt.objects.filter(project=project), "id", "version", "status", "amount"
        ),
        "allocations": _facts(
            ReceiptAllocation.objects.filter(receivable__project=project),
            "id",
            "amount",
            "status",
            "receipt_id",
            "receivable_id",
        ),
    }

    # Bind all financial facts without exposing amounts through project-only grants.
    import hashlib
    import json

    return {"facts_digest": hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()}


def _people_facts(ids):
    from modules.hr.models import EmploymentAssignment, Person

    return {
        "people": _facts(
            Person.objects.filter(pk__in=ids), "id", "status", "person_type", "employment_status"
        ),
        "assignments": _facts(
            EmploymentAssignment.objects.filter(person_id__in=ids),
            "id",
            "person_id",
            "organization_id",
            "position_id",
            "status",
            "is_primary",
            "effective_from",
            "effective_to",
        ),
    }


def domain_preview(actor, command_id, params, *, lock=False):
    import hashlib
    import json

    from django.core.exceptions import PermissionDenied
    from ninja.errors import HttpError

    from erp_server.business import validated

    from ..models import (
        AcceptanceBatch,
        AcceptanceBillingRequest,
        ProjectOutputConfiguration,
        ProjectTrial,
    )
    from .access import check_version, project_for_actor
    from .settlement_access import require_operation

    if lock:
        lock_structure_mutation()
    canonical_params = dict(params)
    params = dict(params)
    if command_id == "trial.result":
        params["id"] = params.pop("trial_id")
    reference = {"id": params["id"]}
    bindings = {"result_reference": reference}
    impact = {"action": command_id, "id": params["id"]}
    if command_id == "application.direct-initiate":
        from modules.approval.services import current_project_tasks

        from .applications import _application_for_actor, validate_direct_initiation

        row = _application_for_actor(actor, params["id"], lock=lock)
        if row.project_type != "ORDINARY":
            raise HttpError(409, "仅支持普通项目申请")
        basis = validate_direct_initiation(actor, row, {"version": params["version"]}, lock=lock)
        from modules.iam.models import ProjectAuthorizationPolicy

        from ..models import Customer
        from ..project_roles import role_ids
        from .creation import valid_pm
        from .project_names import validate_project_name

        if row.project_id:
            raise HttpError(409, "申请已经创建项目")
        requirement = ProjectRequirement.objects.get(pk=row.requirement_id)
        if requirement.is_legacy or requirement.status != "CLAIMING":
            raise HttpError(409, "需求已不在可审核状态")
        pm = valid_pm(row.responsible_pm_id, lock=lock)
        customer = get_object_or_404(Customer, pk=row.snapshot["customer_id"])
        if not customer.project_prefix:
            raise HttpError(409, "客户须已配置项目编号前缀")
        validate_project_name(row.snapshot["project_name"])
        people = {
            pm.pk,
            *(
                row.snapshot.get(key)
                for key in ("deputy_pm_id", "mentor_pm_id")
                if row.snapshot.get(key)
            ),
        }
        for role in ("pa", "qa_lead"):
            people.update(role_ids(row.snapshot, role))
        bindings.update(
            people=_people_facts(people),
            policy_config=_facts(
                ProjectAuthorizationPolicy.objects.all(), "id", "department_id", "role_id"
            ),
            customer=_facts(
                Customer.objects.filter(pk=customer.pk), "id", "status", "project_prefix"
            ),
        )
        bindings.update(
            application=_facts(
                type(row).objects.filter(pk=row.pk),
                "id",
                "version",
                "status",
                "responsible_pm_id",
                "requirement_id",
                "project_id",
            ),
            requirement=_facts(
                ProjectRequirement.objects.filter(pk=row.requirement_id),
                "id",
                "version",
                "status",
                "customer_id",
                "flow_revision",
            ),
            policy=basis,
            snapshot_digest=hashlib.sha256(
                json.dumps(row.snapshot, sort_keys=True).encode()
            ).hexdigest(),
            tasks={
                str(key): {
                    "id": task.pk,
                    "status": task.status,
                    "round": task.round,
                    "assignment_version": task.assignment_version,
                }
                for key, task in current_project_tasks([row.pk]).items()
            },
        )
        impact.update(cancel_pending_tasks=True, creates=["project", "trial"])
        return SensitivePreview(canonical_params, bindings, impact)
    if command_id.startswith("acceptance."):
        from ..acceptance_schemas import AcceptanceConfirm
        from . import acceptances

        if AcceptanceBatch.objects.filter(pk=params["id"], workflow_version=2).exists():
            raise HttpError(409, "此命令仅支持旧版验收")
        operation = {
            "acceptance.confirm": "confirm_acceptance",
            "acceptance.customer-return": "return_customer_acceptance",
            "acceptance.void": "void_acceptance",
        }[command_id]
        batch = acceptances._locked(
            actor, params["id"], params["version"], operation=operation, lock=lock
        )
        project = batch.project
        if command_id == "acceptance.void":
            if batch.status not in acceptances.EDITABLE or acceptances._invoiced(batch):
                raise HttpError(409, "当前验收状态或已开票分摊不允许作废")
        else:
            data = validated(AcceptanceConfirm, {k: v for k, v in params.items() if k != "id"})
            acceptances.validate_customer_confirmation(batch, data)
        bindings.update(project=_project_facts(project), commercial=_commercial_facts(project))
        impact.update(
            is_final=batch.is_final,
            may_reopen_project=bool(batch.is_final and command_id == "acceptance.customer-return"),
        )
        return SensitivePreview(canonical_params, bindings, impact)
    if command_id == "trial.result":
        from ..schemas import TrialResultInput
        from . import trials

        pointer = get_object_or_404(ProjectTrial, pk=params["id"])
        project = project_for_actor(actor, pointer.project_id, lock=lock)
        trials._require_result_editor(actor)
        if not trials.trial_operation(actor, project, "record_trial_result") or (
            params["result"] == "FAILURE"
            and not trials.trial_operation(actor, project, "complete_trial_retrospective")
        ):
            raise PermissionDenied
        rows = ProjectTrial.objects.select_for_update() if lock else ProjectTrial.objects
        trial = rows.get(pk=pointer.pk)
        data = validated(TrialResultInput, {k: v for k, v in params.items() if k != "id"})
        trials.validate_trial_result(project, trial, data)
        bindings.update(
            project=_project_facts(project),
            trial=_facts(
                ProjectTrial.objects.filter(pk=trial.pk),
                "id",
                "version",
                "status",
                "result",
                "failure_reason",
                "responsibility",
                "material_url",
            ),
            outputs=_facts(
                ProjectOutputConfiguration.objects.filter(project=project),
                "id",
                "version",
                "source_status",
                "validated_at",
                "logical_source_id",
                "kind",
                "locator",
                "file_id",
                "file_checksum",
                "sheet_name",
                "field_mapping",
            ),
            commercial=_commercial_facts(project),
        )
        bindings["outputs_digest"] = hashlib.sha256(
            json.dumps(bindings.pop("outputs"), sort_keys=True).encode()
        ).hexdigest()
        if data["result"] == "SUCCESS":
            target = (
                "WAITING_QUOTE"
                if project.flow_revision == 7 or project.commercial_workflow_version == 2
                else "QUOTING"
            )
        elif project.flow_revision < 7:
            target = "ENDED"
        else:
            responsibility = (
                data["responsibility"]
                if data.get("responsibility") is not None
                else trial.responsibility
            )
            material = (
                data["material_url"] if data.get("material_url") is not None else trial.material_url
            )
            target = (
                "TRIAL_FAILED" if responsibility.strip() and material.strip() else "RETROSPECTIVE"
            )
        impact.update(to_status=target)
        return SensitivePreview(canonical_params, bindings, impact)
    if command_id == "settlement.billing-request.complete-zero":
        from .acceptance_billing import validate_zero_request

        pointer = get_object_or_404(AcceptanceBillingRequest, pk=params["id"])
        project = project_for_actor(actor, pointer.project_id, lock=lock)
        require_operation(actor, project, "annotation.create_settlement_invoice")
        rows = (
            AcceptanceBillingRequest.objects.select_for_update()
            if lock
            else AcceptanceBillingRequest.objects
        )
        row = rows.select_related("batch").get(pk=pointer.pk)
        validate_zero_request(row)
        bindings.update(
            project=_project_facts(project),
            commercial=_commercial_facts(project),
            request=_facts(
                AcceptanceBillingRequest.objects.filter(pk=row.pk),
                "id",
                "status",
                "amount",
                "current_target_amount",
                "batch_id",
            ),
            group_member=False,
        )
        impact.update(to_status="COMPLETED")
        return SensitivePreview(canonical_params, bindings, impact)
    project = project_for_actor(actor, params["id"], lock=lock)
    bindings["project"] = _project_facts(project)
    if command_id in {"project.reassign", "project.void"}:
        from . import projects

        if not business_permissions_enabled():
            require_pmo(actor)
        projects.require_project_operation(
            actor,
            project,
            "reassign_project" if command_id == "project.reassign" else "void_project",
        )
        check_version(project, params["version"])
        if command_id == "project.reassign":
            pm = projects.valid_pm(params["pm_id"], lock=lock)
            if project.pm_id == pm.pk:
                raise HttpError(422, "新 PM 与当前 PM 相同")
            bindings["target_pm"] = _people_facts([pm.pk])
            impact.update(pm_id=pm.pk, sync_revision7_work_items=project.flow_revision == 7)
        else:
            if project.status != "WAITING_TRIAL":
                raise HttpError(409, "仅待试标项目可以作废")
            children = _facts(project.children.all(), "id", "version", "status")
            blocked = projects.downstream_blockers(project)
            if any(row["status"] != "VOIDED" for row in children) or blocked:
                raise HttpError(409, "存在有效子项目或下游业务")
            bindings.update(children=children, downstream_blocked=blocked)
            impact["to_status"] = "VOIDED"
    elif command_id.startswith("project.delivery."):
        from .delivery import execution_plan, validate_delivery_action
        from .project_maintenance import maintenance_actions, maintenance_allowed

        action = params["action"]
        if action in {"STAGE_DELIVER", "FINAL_DELIVER"}:
            from erp_server.cli import CliError

            raise CliError("COMMAND_NOT_ENABLED", 409)
        if project.flow_revision >= 7:
            if not maintenance_allowed(actor, project, action):
                raise PermissionDenied
            check_version(project, params["version"])
            if action not in maintenance_actions(actor, project):
                raise HttpError(409, "当前项目状态不允许此操作")
            if action == "PAUSE" and not params["reason"].strip():
                raise HttpError(422, "请填写暂停原因")
            from .stage_invoice_lifecycle import outstanding_stage_acceptances

            outstanding = _facts(outstanding_stage_acceptances(project), "id", "version", "status")
            bindings["outstanding_stage_acceptances"] = outstanding
            target = (
                "PAUSED" if action == "PAUSE" else "STAGE_DELIVERED" if outstanding else "OPERATING"
            )
        else:
            target = validate_delivery_action(actor, project, dict(params))
        bindings.update(
            commercial=_commercial_facts(project), execution_plan=execution_plan(project)
        )
        impact.update(to_status=target or project.status)
    else:
        raise ValueError("Unknown sensitive operation")
    return SensitivePreview(canonical_params, bindings, impact)
