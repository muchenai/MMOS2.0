"""Explicit finance initialization from verified login evidence; no HR or approval writes."""

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.audit import services as audit
from modules.hr.models import Person
from modules.iam import services as iam
from modules.iam.models import FeishuIdentity, LoginGrant, User
from modules.organization.models import Organization
from modules.organization.services import lock_structure_mutation

from ..models import FeishuSyncConfig, FeishuTenant
from .finance_approval_configuration import finance_approval_settings
from .sync_access import full_scope, object_scope, sync_context


def _operator(actor):
    actor = User.objects.filter(
        pk=getattr(actor, "pk", None), is_active=True, is_integration_principal=False
    ).first()
    if (
        actor is None
        or iam.interactive_login_forbidden(actor.pk)
        or iam.person_access_ended(actor.pk)
    ):
        raise PermissionDenied
    if iam.business_permissions_enabled():
        context = sync_context(actor, "integration.manage_mapping")
        if not full_scope(object_scope(context, "integration.manage_mapping")):
            raise PermissionDenied
    elif not actor.has_perm("integration.manage_mapping"):
        raise PermissionDenied
    return actor


def _login_company(config, login_user_id, company_id):
    if type(login_user_id) is not int or login_user_id < 1:
        raise HttpError(422, "finance_approval_login_identity_required")
    user = User.objects.filter(
        pk=login_user_id, is_active=True, is_integration_principal=False
    ).first()
    if user is None or iam.interactive_login_forbidden(user.pk) or iam.person_access_ended(user.pk):
        raise HttpError(409, "finance_approval_login_identity_required")
    grant = LoginGrant.objects.filter(
        user=user, is_active=True, tenant_key=config.tenant_key
    ).first()
    identity = FeishuIdentity.objects.filter(
        user=user,
        is_active=True,
        app_id=settings.FEISHU_CLIENT_ID,
        tenant_key=config.tenant_key,
    ).first()
    if (
        not settings.FEISHU_CLIENT_ID
        or not grant
        or not identity
        or grant.employee_no != identity.employee_no
    ):
        raise HttpError(409, "finance_approval_login_identity_required")
    person = Person.objects.filter(pk=iam.active_person_id(user)).first()
    if person is None:
        raise HttpError(409, "finance_approval_login_company_unconfirmed")
    roots = Organization.objects.filter(
        organization_type="COMPANY",
        status="ACTIVE",
        parent_id__isnull=True,
        company_id__isnull=True,
    )
    if person.company_id is not None:
        if company_id is not None and company_id != person.company_id:
            raise HttpError(409, "finance_approval_login_company_conflict")
        company_id = person.company_id
    elif iam.business_permissions_enabled() or company_id is None or roots.count() != 1:
        # Legacy preview data may lack company fields. Require an explicit unique root;
        # never fill HR fields or infer an employer from display names.
        raise HttpError(409, "finance_approval_login_company_unconfirmed")
    company = roots.filter(pk=company_id).first()
    if company is None:
        raise HttpError(409, "finance_approval_login_company_conflict")
    return company


@sensitive_variables()
def initialize_finance_approval_config(actor, *, login_user_id, company_id=None, apply=False):
    if type(apply) is not bool or (
        company_id is not None and (type(company_id) is not int or company_id < 1)
    ):
        raise HttpError(422, "finance_approval_configuration_invalid")
    if not apply:
        return _initialize(actor, login_user_id, company_id, apply=False)
    with transaction.atomic():
        lock_structure_mutation()
        return _initialize(actor, login_user_id, company_id, apply=True)


def _initialize(actor, login_user_id, company_id, *, apply):
    actor = _operator(actor)
    config = finance_approval_settings()
    company = _login_company(config, login_user_id, company_id)
    tenant = FeishuTenant.objects.filter(tenant_key=config.tenant_key).first()
    if tenant is not None and tenant.status != "ACTIVE":
        raise HttpError(409, "finance_approval_tenant_inactive")
    rows = FeishuSyncConfig.objects.filter(
        app_id=config.app_id, tenant__tenant_key=config.tenant_key
    )
    existing = (rows.select_for_update() if apply else rows).first()
    if existing:
        if (
            existing.company_id != company.pk
            or not existing.read_enabled
            or not existing.approval_enabled
            or existing.writeback_enabled
        ):
            raise HttpError(409, "finance_approval_configuration_conflict")
        existing.full_clean()
    elif apply:
        if tenant is None:
            tenant = FeishuTenant(tenant_key=config.tenant_key, status="ACTIVE")
            tenant.full_clean()
            tenant.save()
        existing = FeishuSyncConfig(
            app_id=config.app_id,
            tenant=tenant,
            company=company,
            read_enabled=True,
            approval_enabled=True,
            writeback_enabled=False,
        )
        existing.full_clean()
        existing.save()
        audit.record_business_operation(
            actor=actor,
            action="feishu_sync.config_initialized",
            object_type="feishu_sync_config",
            object_id=existing.pk,
            after={
                "kind": "configuration",
                "target_id": existing.pk,
                "version": existing.version,
                "config_version": existing.version,
            },
        )
        return _result("CREATED", existing, company.pk, login_user_id)
    return _result("UNCHANGED" if existing else "PREVIEW", existing, company.pk, login_user_id)


def _result(state, row, company_id, login_user_id):
    return {
        "state": state,
        "config_id": row.pk if row else None,
        "company_id": company_id,
        "login_user_id": login_user_id,
        "read_enabled": True,
        "approval_enabled": True,
        "writeback_enabled": False,
    }
