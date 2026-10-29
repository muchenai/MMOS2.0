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
    if project.flow_revision >= 7:
        from .project_startup import mark_project_waiting_start

        mark_project_waiting_start(actor, project, quote, reason)
        return
    from .delivery import _transition

    _transition(actor, project, "ESTABLISHED", reason, {"quote_id": quote.pk})
    if not quote.project_plan.strip():
        _transition(
            actor, project, "OPERATING", "无项目计划，报价通过后开始执行", {"quote_id": quote.pk}
        )
