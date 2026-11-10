"""Batch the same visible approval identities as the finance detail read service."""

from .finance_approval_access import actor_for_finance, finance_record_rows


def finance_approval_link_facts(actor, record_ids):
    from modules.iam.services import finance_field_access

    actor = actor_for_finance(actor)
    access = finance_field_access(actor, "finance_approval")
    return {
        row.pk: {
            "kind": "FINANCE_APPROVAL",
            "label": row.source_instance_code
            if access["source_instance_code"]["read"] == "full"
            else None,
            "detail_path": f"/finance/approvals/records/{row.pk}",
            "project_name": row.project_name if access["project_name"]["read"] == "full" else None,
            "project_code": row.project_code if access["project_code"]["read"] == "full" else None,
            "acceptance_no": "",
            "approval_type": row.approval_type
            if access["approval_type"]["read"] == "full"
            else None,
        }
        for row in finance_record_rows(actor).filter(pk__in=record_ids)
    }
