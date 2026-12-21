"""发薪和报税各自按主体核对。业务权限仍由 IAM 管理。"""

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from modules.iam.services import interactive_user

from ..models import PayrollEntity, PayrollEntityScope
from .payroll_access import has_payroll_permission, require_payroll_permission
from .payroll_audit import record_payroll_sensitive_audit

BANK = "payroll.export_salary_bank"
PREPARE = "payroll.prepare_tax_filing"
EXPORT = "payroll.export_tax_filing"
COMPENSATION = "payroll.confirm_tax_compensation"


def permitted_entities(actor, code):
    if not has_payroll_permission(actor, code):
        return set()
    user = require_payroll_permission(actor, code)
    entities = PayrollEntity.objects.all()
    if not user.is_superuser:
        scope = PayrollEntityScope.objects.filter(
            user=user, purpose="BANK" if code == BANK else "TAX"
        ).first()
        if scope:
            entities = scope.entities.all()
    return set(entities.values_list("pk", flat=True))


def require_entity(actor, code, entity_id):
    if entity_id not in permitted_entities(actor, code):
        raise PermissionDenied
    return require_payroll_permission(actor, code)


@transaction.atomic
def set_payroll_entity_scope(actor, *, user_id, purpose, entity_ids, reason):
    operator = interactive_user(actor)
    if not operator or not operator.is_superuser:
        raise PermissionDenied
    user = (
        get_user_model()
        .objects.select_for_update()
        .filter(pk=user_id, is_superuser=False, is_integration_principal=False)
        .first()
    )
    if not user or purpose not in {"BANK", "TAX"} or not 0 < len(reason.strip()) <= 500:
        raise ValidationError("目标账号、用途或原因无效")
    scope = PayrollEntityScope.objects.filter(user=user, purpose=purpose).first()
    before = sorted(scope.entities.values_list("pk", flat=True)) if scope else None
    after = None if entity_ids is None else sorted(set(entity_ids))
    if before == after:
        return
    if after is None:
        scope.delete()
    else:
        if PayrollEntity.objects.filter(pk__in=after).count() != len(after):
            raise ValidationError("主体不存在")
        if scope is None:
            scope = PayrollEntityScope.objects.create(user=user, purpose=purpose)
        scope.entities.set(after)
    record_payroll_sensitive_audit(
        actor=operator,
        action="PAYROLL_ENTITY_SCOPE",
        object_type="User",
        object_id=user.pk,
        reason=reason.strip(),
        detail={"purpose": purpose, "before": before, "after": after},
    )
