"""申报按人月整体确认。只追加版本，不回写工资调整或代扣。"""

from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from erp_server.cli_helpers import facts_digest

from ..models import PayrollEntity, TaxFilingVersion
from .filing_access import COMPENSATION, PREPARE, permitted_entities
from .filing_read import all_parts, income_sources, latest_versions
from .filing_templates import DOCUMENT_TYPES, PROJECTS
from .monthly_adjustments import draft_month, touch_draft, writable_draft
from .payroll_access import require_payroll_permission
from .payroll_audit import record_payroll_sensitive_audit
from .payroll_identity import (
    ID_CARD_PATTERN,
    decrypt_id_number,
    id_number_digest_for_lookup,
    mask_id_number,
)


@sensitive_variables()
def document(identity):
    if identity is not None:
        value = decrypt_id_number(identity)
        if (
            ID_CARD_PATTERN.fullmatch(value)
            and id_number_digest_for_lookup(value) == identity.id_number_digest
            and mask_id_number(value) == identity.id_number_masked
        ):
            return value
    raise HttpError(409, "人员证件缺失或无法核验")


def source_errors(src):
    errors = []
    if not src["name"].strip():
        errors.append("缺少姓名")
    if src["au"] is None or Decimal(src["au"]) < 0:
        errors.append("报税工资缺失或为负")
    if not src["identity"] or not src["identity"].id_number_digest:
        errors.append("缺少证件")
    if not src["entity_id"]:
        errors.append("缺少工资主体")
    return errors


def decision_entities(source, previous):
    entities = {source["entity_id"]}
    if previous:
        entities.update(part["entity_id"] for part in all_parts(previous))
    return entities


def validate_amounts(src, parts, compensation, debit):
    aq = Decimal(src["aq"])
    if (aq > 0) != (compensation is not None):
        raise HttpError(422, "有赔偿金时须明确单报金额（含零），无赔偿金时留空")
    separate = Decimal(compensation or 0)
    if not 0 <= separate <= aq:
        raise HttpError(422, "单报金额不得为负或超过赔偿金")
    seen = set()
    total = separate
    for part in parts:
        kind, project = part["tax_type"], part["project"]
        key = (part["entity_id"], kind, project)
        if project not in PROJECTS.get(kind, ()) and (kind != "工资薪金" or project):
            raise HttpError(422, "所得项目与申报类型不符")
        if key in seen:
            raise HttpError(422, "同主体、收入类型和所得项目不能重复")
        seen.add(key)
        amount = Decimal(part["amount"])
        if amount < 0:
            raise HttpError(422, "普通收入不得为负")
        part["amount"] = format(amount, ".2f")
        total += amount
    if total != Decimal(src["au"]):
        raise HttpError(422, "普通收入与单报金额合计应等于报税工资")
    if separate and debit == (None, "", "") and len(seen) == 1:
        debit = next(iter(seen))
    if (separate and debit not in seen) or (not separate and debit != (None, "", "")):
        raise HttpError(422, "仅单报正金额时须指定唯一扣减分项")
    return debit


@sensitive_variables()
@transaction.atomic
def confirm(
    actor,
    *,
    month,
    person_id,
    expected_version,
    source_digest,
    document_type,
    parts,
    compensation,
    compensation_entity_id,
    compensation_tax_type,
    compensation_project,
    reason,
    idempotency_key,
):
    user = require_payroll_permission(actor, PREPARE)
    start = draft_month(month)
    parts = [dict(p) for p in parts]
    reason = reason.strip()
    debit = compensation_entity_id, compensation_tax_type or "", compensation_project
    digest = facts_digest(
        [
            month,
            person_id,
            expected_version,
            source_digest,
            document_type,
            parts,
            compensation,
            debit,
            reason,
        ]
    )

    def replay():
        prior = TaxFilingVersion.objects.filter(
            confirmed_by=user, idempotency_key=idempotency_key
        ).first()
        if prior:
            if digest != prior.request_digest:
                raise HttpError(409, "重复提交的申报确认参数不一致")
            owners = {p["entity_id"] for p in all_parts(prior)}
            if not owners <= permitted_entities(user, PREPARE) or (
                prior.compensation is not None
                and not owners <= permitted_entities(user, COMPENSATION)
            ):
                raise PermissionDenied
            return {"version": prior.version}

    if receipt := replay():
        return receipt
    draft = writable_draft(start)
    if receipt := replay():
        return receipt
    source = income_sources(start, [person_id]).get(person_id)
    if not source:
        raise HttpError(409, "该人员不在本月工资范围")
    previous = latest_versions(start, [person_id]).get(person_id)
    owners = decision_entities(source, previous) | {p["entity_id"] for p in parts}
    if not owners <= permitted_entities(user, PREPARE) or (
        (Decimal(source["aq"]) > 0 or (previous and previous.compensation is not None))
        and not owners <= permitted_entities(user, COMPENSATION)
    ):
        raise PermissionDenied
    if (
        expected_version != (previous.version if previous else 0)
        or source_digest != source["source_digest"]
    ):
        raise HttpError(409, "工资依据或申报版本已变化，请刷新后重新核对")
    if "\x00" in reason:
        raise HttpError(422, "更正原因含无效字符")
    if previous and not reason:
        raise HttpError(422, "更正申报时须填写原因")
    errors = source_errors(source)
    if errors:
        raise HttpError(409, "、".join(errors))
    document(source["identity"])
    if document_type not in DOCUMENT_TYPES:
        raise HttpError(422, "证件类型不在模板允许范围内")
    active = set(
        PayrollEntity.objects.filter(is_enabled=True, pk__in=owners).values_list("pk", flat=True)
    )
    if any(p["entity_id"] not in active for p in parts):
        raise HttpError(409, "申报主体已停用")
    entity, kind, project = validate_amounts(source, parts, compensation, debit)
    try:
        with transaction.atomic():
            version = TaxFilingVersion.objects.create(
                month=start,
                person_id=person_id,
                version=expected_version + 1,
                source_digest=source_digest,
                taxable=source["au"],
                compensation_base=source["aq"],
                compensation=compensation,
                compensation_entity_id=entity,
                compensation_tax_type=kind,
                compensation_project=project,
                parts=parts,
                document_type=document_type,
                reason=reason,
                confirmed_by=user,
                idempotency_key=idempotency_key,
                request_digest=digest,
            )
    except IntegrityError:
        if receipt := replay():
            return receipt
        raise
    touch_draft(draft)
    record_payroll_sensitive_audit(
        actor=user,
        action="TAX_FILING_CONFIRMED",
        object_type="TaxFilingVersion",
        object_id=version.pk,
        person_id=person_id,
        reason=reason,
        detail={
            "month": month,
            "version": version.version,
            "source_digest": source_digest,
            "entities": sorted(owners),
            "previous_id": previous.pk if previous else None,
            "parts": parts,
            "taxable": source["au"],
            "compensation_base": source["aq"],
            "compensation": compensation,
            "previous_compensation": str(previous.compensation)
            if previous and previous.compensation is not None
            else None,
        },
    )
    return {"version": version.version}
