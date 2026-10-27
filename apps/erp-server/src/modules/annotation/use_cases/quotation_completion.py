"""Shared signing requirements and project transitions for successful quotations."""

from ninja.errors import HttpError

from modules.integration.services import validate_file_reference

SIGNING_FIELDS = (
    "aidp_project_id",
    "aidp_subproject_id",
    "signing_confirmation_result",
    "signing_confirmed_at",
    "signing_file_id",
)


def validate_draft_signing(actor, project, payload):
    if payload.get("signing_file_id"):
        validate_file_reference(
            actor, payload["signing_file_id"], project_id=project.pk, purpose="SIGNING"
        )


def apply_signing(actor, project, quote, payload):
    quote.signing_required_at_review = project.customer.requires_quotation_signing
    fields = ["signing_required_at_review"]
    if not quote.signing_required_at_review:
        return fields
    payload = {
        key: value if value is not None else getattr(quote, key)
        for key, value in {key: payload.get(key) for key in SIGNING_FIELDS}.items()
    }
    if (
        payload.get("signing_confirmation_result") != "CONFIRMED"
        or payload.get("signing_confirmed_at") is None
        or payload.get("signing_file_id") is None
    ):
        raise HttpError(422, "该客户提交报价前须已确认签单、填写确认时间并上传签单凭证")
    validate_file_reference(
        actor, payload["signing_file_id"], project_id=project.pk, purpose="SIGNING"
    )
    fields += [
        "aidp_project_id",
        "aidp_subproject_id",
        "signing_confirmation_result",
        "signing_confirmed_at",
        "signing_file_id",
    ]
    for field in fields[1:]:
        value = payload.get(field)
        if field in {"aidp_project_id", "aidp_subproject_id"}:
            value = value or ""
        setattr(quote, field, value.strip() if isinstance(value, str) else value)
    return fields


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
