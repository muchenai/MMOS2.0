"""Public project projection for controlled attachments."""

from django.core.exceptions import PermissionDenied

from modules.iam.services import business_permissions_enabled, project_has_permission

from .access import project_for_actor
from .settlement_access import operation_allowed


def project_file_access(actor, project_id, *, purpose=None, write=False, lock=False, file_id=None):
    if purpose == "OUTPUT":
        from .output_sources import output_project

        project = output_project(actor, project_id, write=write, lock=lock)
        return {"project_id": project.pk}
    if purpose == "SIGNING":
        from .project_signing_management import signing_project

        project = signing_project(actor, project_id, write=write, lock=lock)
        return {"project_id": project.pk}
    project = project_for_actor(actor, project_id, lock=lock)
    if purpose == "INVOICE":
        from modules.iam.services import require_finance_fields, require_finance_workspace

        context = require_finance_workspace(actor)
        require_finance_fields(
            actor,
            "invoice",
            ("invoice_file",),
            action="edit" if write else "export",
            owner_person_id=project.pm_id,
            context=context,
        )
        code = (
            "annotation.create_settlement_invoice"
            if write
            else "annotation.view_settlement_invoice"
        )
        if not operation_allowed(actor, project, code):
            raise PermissionDenied
        if not write and file_id is not None:
            from ..models.settlement import SettlementInvoice
            from .acceptance_groups import scoped_group_rows

            linked = SettlementInvoice.objects.filter(invoice_file_id=file_id, group__isnull=False)
            if linked.exclude(group__in=scoped_group_rows(actor, finance=True)).exists():
                raise PermissionDenied
            from ..models import AcceptanceApprovalMember

            owners = (
                AcceptanceApprovalMember.objects.filter(group_id__in=linked.values("group_id"))
                .values_list("batch__project__pm_id", flat=True)
                .distinct()
            )
            for owner in owners:
                require_finance_fields(
                    actor,
                    "invoice",
                    ("invoice_file",),
                    action="export",
                    owner_person_id=owner,
                    context=context,
                )
        return {"project_id": project.pk}
    if purpose == "PROFIT" and write:
        from ..models import ProjectQuote
        from .quotation_amendment_queries import TERMINAL

        if (
            project.status not in TERMINAL
            and ProjectQuote.objects.filter(
                project=project, is_legacy=False, status="SUCCEEDED"
            ).exists()
            and project_has_permission(
                actor, "annotation.view_quotation", owner_person_id=project.pm_id
            )
            and any(
                project_has_permission(actor, "annotation." + code, owner_person_id=project.pm_id)
                for code in (
                    "request_quotation_amendment",
                    "apply_quotation_amendment",
                    "review_quotation_amendment",
                )
            )
        ):
            return {"project_id": project.pk}
    if business_permissions_enabled():
        if purpose == "PROFIT":
            codes = ("change_quotation",) if write else ("view_quotation",)
        elif purpose in {"EVIDENCE", "ACCEPTANCE"}:
            codes = (
                ("create_acceptance", "edit_acceptance", "submit_acceptance")
                if write
                else ("view_acceptance",)
            )
        else:
            raise PermissionDenied
        if not any(operation_allowed(actor, project, "annotation." + code) for code in codes):
            if (
                not write
                and file_id is not None
                and purpose in {"EVIDENCE", "ACCEPTANCE"}
                and operation_allowed(actor, project, "annotation.view_settlement_invoice")
            ):
                from ..models import AcceptanceApprovalMember
                from .acceptance_groups import scoped_group_rows

                field = "evidence_file_id" if purpose == "EVIDENCE" else "acceptance_file_id"
                approved = AcceptanceApprovalMember.objects.filter(
                    batch__project_id=project_id,
                    snapshot__project_id=project_id,
                    **{f"snapshot__{field}": file_id},
                )
                if approved.filter(group__in=scoped_group_rows(actor, finance=True)).exists():
                    return {"project_id": project.pk}
            raise PermissionDenied
        return {"project_id": project.pk}
    permissions = (
        ("annotation.view_quotation", "annotation.change_quotation")
        if purpose == "PROFIT" and write
        else ("annotation.change_project" if write else "annotation.view_project",)
    )
    if not all(
        project_has_permission(actor, permission, owner_person_id=project.pm_id)
        for permission in permissions
    ):
        raise PermissionDenied
    return {"project_id": project.pk}
