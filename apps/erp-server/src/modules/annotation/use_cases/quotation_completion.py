"""Quotation transitions; signing is maintained independently on the project."""

from ninja.errors import HttpError

SIGNING_FIELDS = (
    "aidp_project_id",
    "aidp_subproject_id",
    "signing_confirmation_result",
    "signing_confirmed_at",
    "signing_file_id",
)


def validate_draft_signing(actor, project, payload):
    if any(payload.get(field) not in (None, "") for field in SIGNING_FIELDS):
        raise HttpError(422, "签单资料请由PMO在项目详情的客户标识与签单中维护")


def apply_signing(actor, project, quote, payload):
    validate_draft_signing(actor, project, payload)
    # Existing quotation signing snapshots remain immutable historical evidence.
    return []


def establish_quoted_project(actor, project, quote, reason):
    # Both effective paths (direct submit, review approval) pass here; adopt before the
    # deferred early return so a quote completed after startup still reaches the project.
    from .quoted_efficiency import adopt_quoted_efficiency

    adopt_quoted_efficiency(project, quote)
    if quote.manual_closure_id:
        return
    if project.flow_revision >= 7:
        from .project_startup import mark_project_waiting_start

        if quote.is_deferred_completion and project.status != "WAITING_START":
            return
        mark_project_waiting_start(actor, project, quote, reason)
        return
    from .delivery import _transition

    _transition(actor, project, "OPERATING", reason or "报价通过后开始执行", {"quote_id": quote.pk})
