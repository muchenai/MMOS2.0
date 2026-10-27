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
        from ..models import ProjectQuote
        from .quotation_queries import quotation_project, quote_capabilities

        project = quotation_project(actor, project_id, lock=lock)
        if write:
            quote = (
                ProjectQuote.objects.filter(project=project, is_legacy=False)
                .order_by("-round")
                .first()
            )
            capabilities = quote_capabilities(actor, project, quote)
            if project.flow_revision >= 7:
                if not capabilities["can_confirm_signing"]:
                    raise PermissionDenied
                return {"project_id": project.pk}
            if not (
                project.customer.requires_quotation_signing
                and (
                    capabilities["can_review"]
                    or capabilities["can_submit_directly"]
                    and any(capabilities[key] for key in ("can_create", "can_edit", "can_requote"))
                )
            ):
                raise PermissionDenied
        return {"project_id": project.pk}
    project = project_for_actor(actor, project_id, lock=lock)
    if purpose == "INVOICE":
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
