"""Three fixed quotation policies; configuration selects candidates but grants no authority."""

from django.core import signing
from django.db import transaction
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.organization.models import Organization
from modules.organization.services import lock_structure_mutation

from ..models import QuotationApprovalPolicy, QuotationApprovalPolicyVersion
from ..quotation_policy_schemas import QuotationPolicyInput, QuotationPolicySave
from .routing import _assert_finishable, _sources, require_admin

KINDS = tuple(QuotationApprovalPolicy.Kind.values)
DEFAULT_MODE = QuotationApprovalPolicy.Mode.AUTHORIZED_BYPASS


def validate_kind(kind):
    if kind not in KINDS:
        raise HttpError(422, "不支持的固定报价审批类型")


def preview_token(payload):
    return signing.dumps(payload, salt="quotation-policy-preview", compress=True)


def verify_preview(token, payload):
    try:
        saved = signing.loads(token, salt="quotation-policy-preview", max_age=900)
    except signing.BadSignature:
        raise HttpError(409, "预览已失效，请重新预览") from None
    if saved != payload:
        raise HttpError(409, "配置、身份或权限已变化，请重新预览")


def _payload(kind, data):
    from .quotation_routing import quotation_candidates

    validate_kind(kind)
    policy = QuotationApprovalPolicy.objects.filter(kind=kind).first()
    if data["version"] != (policy.version if policy else 0):
        raise HttpError(409, "配置版本已更新")
    if not data["reason"].strip():
        raise HttpError(422, "变更原因必须为1至1000字")
    sources = _sources(data)
    rows = quotation_candidates(kind, sources)
    if data["mode"] == "REQUIRED":
        _assert_finishable(rows)
    return dict(
        kind=kind,
        version=data["version"],
        mode=data["mode"],
        sources=sources,
        candidates=rows,
        reason=data["reason"].strip(),
    )


def preview_quotation_policy(actor, kind, data):
    require_admin(actor)
    data = QuotationPolicyInput.model_validate(data).model_dump()
    payload = _payload(kind, data)
    return {"candidates": payload["candidates"], "preview_token": preview_token(payload)}


@transaction.atomic
def save_quotation_policy(actor, kind, data):
    lock_structure_mutation()
    require_admin(actor)
    data = QuotationPolicySave.model_validate(data).model_dump()
    payload = _payload(kind, data)
    verify_preview(data["preview_token"], payload)
    policy, _ = QuotationApprovalPolicy.objects.get_or_create(kind=kind)
    before = dict(kind=kind, version=policy.version, mode=policy.mode)
    policy.version += 1
    policy.mode = data["mode"]
    policy.save(update_fields=["version", "mode"])
    QuotationApprovalPolicyVersion.objects.create(
        policy=policy,
        version=policy.version,
        mode=policy.mode,
        sources=payload["sources"],
        preview=payload["candidates"],
        reason=payload["reason"],
        actor=actor,
    )
    record_business_operation(
        actor=actor,
        action="approval.quotation_policy_published",
        object_type="quotation_approval_policy",
        object_id=policy.pk,
        before=before,
        after=dict(kind=kind, version=policy.version, mode=policy.mode),
        reason=payload["reason"],
    )
    return quotation_policy_detail(actor, kind)


def quotation_policy_detail(actor, kind):
    from modules.iam.services import user_display_names

    require_admin(actor)
    validate_kind(kind)
    policy = QuotationApprovalPolicy.objects.filter(kind=kind).first()
    versions = list(policy.versions.order_by("-version")) if policy else []
    actor_names = user_display_names(row.actor_id for row in versions)
    latest = versions[0] if versions else None
    sources = latest.sources if latest else {"person_ids": [], "departments": []}
    return dict(
        kind=kind,
        configured=bool(latest),
        mode=latest.mode if latest else DEFAULT_MODE,
        version=policy.version if policy else 0,
        **sources,
        department_labels=[
            {"id": row.pk, "name": row.organization_name}
            for row in Organization.objects.filter(
                pk__in=[row["id"] for row in sources["departments"]]
            ).order_by("pk")
        ],
        candidates=latest.preview if latest else [],
        history=[
            dict(
                version=row.version,
                mode=row.mode,
                reason=row.reason,
                actor_id=row.actor_id,
                actor_name=actor_names.get(row.actor_id, "姓名未维护"),
                created_at=row.created_at,
            )
            for row in versions
        ],
    )


def quotation_policy_list(actor):
    return {"items": [quotation_policy_detail(actor, kind) for kind in KINDS]}
