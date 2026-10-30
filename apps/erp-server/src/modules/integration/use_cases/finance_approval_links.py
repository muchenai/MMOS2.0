"""Batch the same visible approval identities as the finance detail read service."""

from .finance_approval_access import actor_for_finance, finance_record_rows


def finance_approval_link_facts(actor, record_ids):
    actor = actor_for_finance(actor)
    return {
        row.pk: {
            "kind": "FINANCE_APPROVAL",
            "label": row.source_instance_code,
            "detail_path": f"/finance/approvals/records/{row.pk}",
            "project_name": row.project_name,
            "project_code": row.project_code,
            "acceptance_no": "",
            "approval_type": row.approval_type,
        }
        for row in finance_record_rows(actor).filter(pk__in=record_ids)
    }
