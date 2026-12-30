import hashlib
import json

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.approval.services import (
    freeze_quotation_routing,
    open_business_task,
    quotation_policy_decision,
)
from modules.audit.services import record_business_operation
from modules.integration.services import validate_file_reference
from modules.organization.services import lock_structure_mutation

from ..models import (
    ProjectQuote,
    ProjectQuoteEvent,
)
from ..quotation_schemas import (
    QuotationCreate,
    QuotationSigningInput,
    QuotationSubmit,
    QuotationUpdate,
)
from .access import check_url
from .quotation_completion import apply_signing, establish_quoted_project
from .quotation_decisions import quotation_eligibility_decision, quotation_eligibility_reason
from .quotation_queries import (
    can_submit_directly,
    quotation_project,
    quotation_result,
    source_for_project,
)
from .quoted_efficiency import PIECEWORK, draft_efficiency


def fingerprint(data):
    return hashlib.sha256(
        json.dumps(data, cls=DjangoJSONEncoder, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


# Optional inputs added after release: an empty value must not invalidate pre-upgrade receipts.
UPGRADE_OPTIONAL_FIELDS = frozenset(
    {*QuotationSigningInput.model_fields, "quoted_efficiency", "manual_closure_id"}
)


def quotation_fingerprint(payload):
    return fingerprint(
        {
            key: value
            for key, value in payload.items()
            if key not in UPGRADE_OPTIONAL_FIELDS or value is not None
        }
    )


def _create_fingerprint(payload, data, previous):
    # On a returned round an omitted value inherits the prior efficiency, but null clears it.
    # Empty pre-upgrade quotes still use the original fingerprint.
    if (
        previous
        and not payload.get("manual_closure_id")
        and "quoted_efficiency" not in data
        and data.get("pricing_method", previous.pricing_method) == PIECEWORK
    ):
        payload = payload | {"quoted_efficiency": previous.quoted_efficiency}
    return quotation_fingerprint(payload)


def serializable(data):
    return json.loads(json.dumps(data, cls=DjangoJSONEncoder))


def replay_response(quote, response_key):
    # Pre-subproject receipts retain their frozen business values. The persisted
    # quote source supplies only the type metadata introduced by this release.
    return {
        "project_type": quote.source,
        "source_type": quote.source,
        "source_application_id": quote.source_application_id,
        **quote.details[response_key],
    }


def lock_idempotency(actor, key, kind):
    key = int.from_bytes(
        hashlib.sha256(f"quote:{kind}:{actor.pk}:{key}".encode()).digest()[:8], signed=True
    )
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [key])


def quote_snapshot(quote):
    return serializable(
        {
            field: getattr(quote, field)
            for field in (
                "id",
                "project_id",
                "trial_result_revision_id",
                "round",
                "previous_quote_id",
                "status",
                "pricing_method",
                "unit_price",
                "currency",
                "project_plan",
                "theoretical_output",
                "profit_file_id",
                "profit_url",
                "aidp_project_id",
                "aidp_subproject_id",
                "signing_confirmation_result",
                "signing_confirmed_at",
                "signing_file_id",
                "signing_required_at_review",
                "version",
                "submitted_at",
                "submitted_by_id",
            )
        }
        | {"source": quote.details.get("source", {})}
        | (
            {"quotation_policy": quote.details["quotation_policy"]}
            if quote.details.get("quotation_policy")
            else {}
        )
        # Only present when filled: amendment reviews recompute preview fingerprints from
        # this snapshot, so pre-upgrade (empty) quotes must keep their original shape.
        | (
            {"quoted_efficiency": quote.quoted_efficiency}
            if quote.quoted_efficiency is not None
            else {}
        )
    )


def record_quote_event(actor, quote, action, *, before=None, reason=""):
    after = quote_snapshot(quote)
    ProjectQuoteEvent.objects.create(
        quote=quote, actor=actor, action=action, before=before or {}, after=after, reason=reason
    )
    record_business_operation(
        actor=actor,
        action=f"quotation.{action.lower()}",
        object_type="project_quote",
        object_id=quote.pk,
        before=before or {},
        after=after,
        reason=reason,
    )


def require_eligible(project, *, review=False):
    source = source_for_project(project)
    decision = quotation_eligibility_decision(project, source, review=review)
    if not decision.allowed:
        raise HttpError(409, quotation_eligibility_reason(decision))
    return source


def validate_material(actor, project, payload):
    check_url(payload.get("profit_url"))
    file_id = payload.get("profit_file_id")
    if file_id:
        validate_file_reference(actor, file_id, project_id=project.pk, purpose="PROFIT")
    if file_id and payload.get("profit_url"):
        raise HttpError(422, "利润材料请选择附件或链接其中一种")


def locked_quote(actor, quote_id, *, write=True):
    pointer = get_object_or_404(
        ProjectQuote.objects.only("id", "project_id"), pk=quote_id, is_legacy=False
    )
    project = quotation_project(actor, pointer.project_id, write=write, lock=True)
    quote = get_object_or_404(
        ProjectQuote.objects.select_for_update(), pk=pointer.pk, project=project
    )
    if project.flow_revision < 7 and (
        project.project_type == "SUBPROJECT" or quote.source == "SUBPROJECT"
    ):
        raise HttpError(409, "子项目报价只能通过子项目立项审核确认")
    return project, quote


def check_quote_version(quote, version):
    if quote.version != version:
        raise HttpError(409, "报价已更新，请刷新后重试")


def submit_locked(actor, project, quote, *, signing=None, key=None, request_hash=""):
    if quote.status != "DRAFT":
        raise HttpError(409, "只有草稿可以提交")
    source = require_eligible(project)
    if quote.manual_closure_id != source["manual_closure_id"]:
        raise HttpError(409, "项目结束记录已变更，请重新创建报价")
    if quote.trial_result_revision_id != source["trial_result_revision_id"]:
        raise HttpError(409, "试标来源已变更，请重新创建报价")
    if not quote.pricing_method or quote.unit_price is None or quote.unit_price <= 0:
        raise HttpError(422, "提交报价须选择计价方式并填写正单价")
    validate_material(
        actor, project, {"profit_file_id": quote.profit_file_id, "profit_url": quote.profit_url}
    )
    before = quote_snapshot(quote)
    policy = (
        {"direct": True}
        if project.flow_revision >= 7
        else quotation_policy_decision(
            actor,
            "ORDINARY_QUOTATION",
            project.pm_id,
            has_bypass=can_submit_directly(actor, project),
            for_submission=True,
        )
    )
    direct = policy["direct"]
    if project.flow_revision < 7:
        quote.details["quotation_policy"] = {
            key: value for key, value in policy.items() if key != "candidates"
        }
    apply_signing(actor, project, quote, signing or {})
    from .quotation_timing import deferred_completion

    quote.is_deferred_completion = deferred_completion(project)
    if quote.is_deferred_completion:
        quote.details["completion_stage"] = project.status
    quote.status = "SUCCEEDED" if direct else "SUBMITTED"
    quote.submitted_by = actor
    quote.submitted_at = timezone.now()
    quote.submit_idempotency_key = key
    quote.submit_request_hash = request_hash
    quote.updated_by = actor
    quote.version += 1
    quote.save()
    record_quote_event(actor, quote, "SUBMIT", before=before)
    if direct:
        reason = (
            "PMO确认最终报价"
            if project.flow_revision >= 7
            else "独立报价免审权限及报价策略允许直接生效"
        )
        record_quote_event(actor, quote, "APPROVE", before=before, reason=reason)
        establish_quoted_project(actor, project, quote, reason)
        from ..services import sync_project_quotation_work

        if not quote.manual_closure_id:
            sync_project_quotation_work(project)
    else:
        task = open_business_task(
            approval_type="PROJECT_QUOTATION",
            object_type="project_quote",
            object_id=quote.pk,
            initiator_id=actor.pk,
            round=quote.round,
            snapshot=quote_snapshot(quote)
            | {
                "project_name": project.project_name,
                "customer_name": project.customer.customer_name,
            },
        )
        freeze_quotation_routing(task, policy)
        from .delivery import _transition

        _transition(actor, project, "QUOTING", "报价提交，等待PMO审核", {"quote_id": quote.pk})


@transaction.atomic
def quotation_create(actor, data):
    actor = fresh_quote_actor(actor)
    lock_structure_mutation()
    payload = validated(QuotationCreate, data)
    project = quotation_project(actor, payload["project_id"], write=True, lock=True)
    if project.project_type == "SUBPROJECT" and project.flow_revision < 7:
        raise HttpError(409, "子项目报价只能通过子项目立项审核确认")
    lock_idempotency(actor, payload["idempotency_key"], "create")
    previous_request = ProjectQuote.objects.filter(
        created_by=actor, is_legacy=False, idempotency_key=payload["idempotency_key"]
    ).first()
    if previous_request:
        request_hash = _create_fingerprint(payload, data, previous_request.previous_quote)
        if previous_request.request_hash != request_hash:
            raise HttpError(409, "幂等键已用于不同报价")
        return replay_response(previous_request, "create_response")
    source = require_eligible(project)
    closure_id = source["manual_closure_id"]
    if payload["manual_closure_id"] != closure_id:
        raise HttpError(409, "报价来源不匹配，请刷新项目后重新报价")
    previous = (
        ProjectQuote.objects.select_for_update()
        .filter(project=project, is_legacy=False)
        .order_by("-round")
        .first()
    )
    if (
        previous
        and previous.status != "RETURNED"
        and not (closure_id and previous.status == "TERMINATED")
    ):
        raise HttpError(409, "项目已有活动或已通过报价")
    validate_material(actor, project, payload)
    fields = {
        field: payload[field]
        for field in (
            "pricing_method",
            "unit_price",
            "quoted_efficiency",
            "project_plan",
            "theoretical_output",
            "profit_file_id",
            "profit_url",
        )
    }
    if previous and not closure_id:
        for field in fields:
            if field not in data:
                fields[field] = getattr(previous, field)
        validate_material(actor, project, fields)
    from .quotation_completion import validate_draft_signing

    validate_draft_signing(actor, project, payload)
    fields["pricing_method"] = fields["pricing_method"] or ""
    fields["quoted_efficiency"] = draft_efficiency(
        fields["pricing_method"],
        fields["quoted_efficiency"],
        explicit="quoted_efficiency" in data,
    )
    from .quotation_timing import needs_trial

    source_application_id = None
    if closure_id:
        source_type = "SUPPLEMENTARY"
    elif needs_trial(project):
        source_type = "ORDINARY"
    else:
        source_type = "SUBPROJECT" if project.project_type == "SUBPROJECT" else "INITIATION"
        source_application_id = source["initiation_id"]
    quote = ProjectQuote.objects.create(
        project=project,
        source=source_type,
        manual_closure_id=closure_id,
        source_application_id=source_application_id,
        trial_result_revision_id=source["trial_result_revision_id"],
        round=previous.round + 1 if previous else 1,
        previous_quote=previous,
        status="DRAFT",
        created_by=actor,
        updated_by=actor,
        idempotency_key=payload["idempotency_key"],
        request_hash=_create_fingerprint(payload, data, previous),
        is_legacy=False,
        details={"source": serializable(source)},
        **fields,
    )
    record_quote_event(actor, quote, "CREATE")
    if payload["submit"]:
        submit_locked(actor, project, quote, signing=payload)
    result = serializable(quotation_result(actor, quote, project))
    quote.details["create_response"] = result
    quote.save(update_fields=["details"])
    return result


@transaction.atomic
def quotation_update(actor, quote_id, data):
    actor = fresh_quote_actor(actor)
    lock_structure_mutation()
    payload = validated(QuotationUpdate, data)
    project, quote = locked_quote(actor, quote_id)
    check_quote_version(quote, payload["version"])
    require_eligible(project)
    if quote.status != "DRAFT":
        raise HttpError(409, "已提交报价不可修改，请退回后建立新一轮草稿")
    before = quote_snapshot(quote)
    from .quotation_completion import SIGNING_FIELDS, validate_draft_signing

    validate_draft_signing(actor, project, payload)
    # PATCH preserves omitted fields; explicit null clears nullable materials/pricing.
    for field in data:
        if field != "version" and field not in SIGNING_FIELDS:
            value = payload[field]
            setattr(
                quote,
                field,
                value
                if field
                in {
                    "unit_price",
                    "quoted_efficiency",
                    "profit_file_id",
                    "signing_file_id",
                    "signing_confirmed_at",
                }
                else value or "",
            )
    quote.quoted_efficiency = draft_efficiency(
        quote.pricing_method, quote.quoted_efficiency, explicit="quoted_efficiency" in data
    )
    validate_material(
        actor, project, {"profit_file_id": quote.profit_file_id, "profit_url": quote.profit_url}
    )
    quote.updated_by = actor
    quote.version += 1
    quote.save()
    record_quote_event(actor, quote, "EDIT", before=before)
    return quotation_result(actor, quote, project)


@transaction.atomic
def quotation_submit(actor, quote_id, data):
    actor = fresh_quote_actor(actor)
    lock_structure_mutation()
    payload = validated(QuotationSubmit, data)
    project, quote = locked_quote(actor, quote_id)
    lock_idempotency(actor, payload["idempotency_key"], "submit")
    request_hash = quotation_fingerprint({"quote_id": quote_id, **payload})
    previous = ProjectQuote.objects.filter(
        submitted_by=actor, is_legacy=False, submit_idempotency_key=payload["idempotency_key"]
    ).first()
    if previous:
        if previous.submit_request_hash != request_hash:
            raise HttpError(409, "幂等键已用于不同提交")
        return replay_response(previous, "submit_response")
    check_quote_version(quote, payload["version"])
    submit_locked(
        actor,
        project,
        quote,
        signing=payload,
        key=payload["idempotency_key"],
        request_hash=request_hash,
    )
    result = serializable(quotation_result(actor, quote, project))
    quote.details["submit_response"] = result
    quote.save(update_fields=["details"])
    return result


def fresh_quote_actor(actor):
    actor = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if actor is None:
        raise PermissionDenied
    return actor
