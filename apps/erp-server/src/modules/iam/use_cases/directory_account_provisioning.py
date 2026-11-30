"""精确独立授权、稳定映射和有效任职下的单人账号命令。"""

import hashlib
import json
from dataclasses import asdict
from uuid import uuid4

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError
from pydantic import Field, StrictInt

from erp_server.business import NonEmpty, StrictSchema, validated
from modules.audit import services as audit
from modules.hr.models import Person
from modules.integration.models import FeishuPersonMapping
from modules.organization.services import lock_structure_mutation

from ..models import DirectoryAccountReceipt, FeishuIdentity, LoginGrant, User, UserPersonLink
from ..types import DirectoryAccountCommand, OrganizationObjectScope
from .assignment_authorization import advance_authorization_revision
from .business_authorization import business_authorization_summary
from .company_qualification import company_assignment_qualification
from .integration_authorization import interactive_login_forbidden, require_sync_operation


class _Input(StrictSchema):
    company_id: StrictInt = Field(gt=0)
    person_id: StrictInt = Field(gt=0)
    assignment_version: StrictInt = Field(ge=0)
    mapping_id: StrictInt = Field(gt=0)
    mapping_version: StrictInt = Field(gt=0)
    idempotency_key: NonEmpty = Field(max_length=128, pattern=r"^\S+$")


def _hash(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


def _target(actor, person_id, mapping_id):
    require_sync_operation(actor, "iam.provision_directory_accounts")
    context = business_authorization_summary(actor, granular=True)
    rows = Person.objects.all()
    for code in ("iam.provision_directory_accounts", "hr.view_people"):
        rows = rows.filter(
            context["object_scopes"].get(code, OrganizationObjectScope()).people_filter()
        )
    person = get_object_or_404(rows, pk=person_id)
    mapping = get_object_or_404(
        FeishuPersonMapping.objects.select_related("tenant"),
        pk=mapping_id,
        person=person,
        app_id=settings.FEISHU_CLIENT_ID,
        tenant__tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
        tenant__status="ACTIVE",
    )
    return person, mapping


def _inspect(person, mapping):
    tenant_key, app_id = mapping.tenant.tenant_key, mapping.app_id
    grant = (
        LoginGrant.objects.select_related("user")
        .filter(tenant_key=tenant_key, employee_no=person.employee_no)
        .first()
    )
    identities = FeishuIdentity.objects.filter(app_id=app_id, tenant_key=tenant_key)
    identity = identities.filter(open_id=mapping.open_id).first()
    link = UserPersonLink.objects.filter(person=person).first()
    user = grant.user if grant else None
    # A LEAVING person inside a verified resignation plan qualifies until its access cutoff;
    # without such a plan the cutoff is unknown, so the person stays ineligible.
    invalid = (
        mapping.employee_no_snapshot != person.employee_no
        or company_assignment_qualification(person.pk, allow_leaving=True) != "VALID"
        or not person.employee_no
        or not mapping.open_id
        or identities.filter(employee_no=person.employee_no)
        .exclude(open_id=mapping.open_id)
        .exists()
        or grant
        and (not grant.is_active or not user.is_active or interactive_login_forbidden(user.pk))
        or identity
        and (
            not identity.is_active
            or not user
            or identity.user_id != user.pk
            or identity.employee_no != person.employee_no
        )
        or link
        and (not user or link.user_id != user.pk)
        or user
        and UserPersonLink.objects.filter(user=user).exclude(person=person).exists()
        or user
        and identities.filter(user=user).exclude(open_id=mapping.open_id).exists()
    )
    for field, identity_field in (("user_id", "feishu_user_id"), ("union_id", "union_id")):
        value = getattr(mapping, field)
        if (
            value
            and identities.filter(**{identity_field: value})
            .exclude(open_id=mapping.open_id)
            .exists()
        ):
            invalid = True
        if (
            identity
            and getattr(identity, identity_field)
            and getattr(identity, identity_field) != (value or "")
        ):
            invalid = True
    state = "CONFLICT" if invalid else "READY" if grant and identity and link else "ELIGIBLE"
    basis = dict(
        person_id=person.pk,
        company_id=person.company_id,
        assignment_version=person.assignment_version,
        mapping_id=mapping.pk,
        mapping_version=mapping.version,
        employee_no=person.employee_no,
        external_ids=[mapping.open_id, mapping.user_id, mapping.union_id],
        grant=list(
            LoginGrant.objects.filter(pk=grant.pk).values(
                "id", "user_id", "is_active", "updated_at"
            )
        )
        if grant
        else [],
        identity=list(
            identities.filter(pk=identity.pk).values(
                "id",
                "user_id",
                "is_active",
                "employee_no",
                "open_id",
                "union_id",
                "feishu_user_id",
                "updated_at",
            )
        )
        if identity
        else [],
        link=link.pk if link else None,
        user=dict(
            id=user.pk,
            is_active=user.is_active,
            auth_version=user.auth_version,
            is_integration_principal=user.is_integration_principal,
        )
        if user
        else None,
        status=state,
    )
    return state, _hash(basis), grant, identity, link


def directory_account_readiness(actor, *, person_id, mapping_id):
    person, mapping = _target(actor, person_id, mapping_id)
    state, fingerprint, _, _, _ = _inspect(person, mapping)
    return dict(
        person_id=person.pk,
        status=state,
        fingerprint=fingerprint,
        assignment_version=person.assignment_version,
        mapping_version=mapping.version,
    )


@transaction.atomic
def provision_directory_account(actor, command: DirectoryAccountCommand):
    if not isinstance(command, DirectoryAccountCommand):
        raise HttpError(422, "账号开通必须使用明确的人员映射命令")
    data = validated(_Input, asdict(command))
    lock_structure_mutation()
    person, mapping = _target(actor, data["person_id"], data["mapping_id"])
    if not settings.FEISHU_DIRECTORY_ACCOUNTS_ENABLED:
        raise HttpError(503, "独立账号开通尚未开放")
    if (
        person.company_id != data["company_id"]
        or person.assignment_version != data["assignment_version"]
        or mapping.version != data["mapping_version"]
    ):
        raise HttpError(409, "人员任职或飞书映射已变化")
    state, _, grant, identity, link = _inspect(person, mapping)
    if state == "CONFLICT":
        raise HttpError(409, "人员资格或账号身份冲突，请人工核实")
    request_hash = _hash(dict(actor_id=actor.pk, **data))
    previous = DirectoryAccountReceipt.objects.filter(
        actor=actor, idempotency_key=data["idempotency_key"]
    ).first()
    if previous:
        if previous.request_digest != request_hash:
            raise HttpError(409, "账号开通幂等键已用于其他请求")
        return previous
    created, identity_created, link_created = grant is None, identity is None, link is None
    if created:
        user = User(username=f"feishu_{uuid4().hex}")
        user.set_unusable_password()
        user.save()
        grant = LoginGrant.objects.create(
            user=user,
            tenant_key=mapping.tenant.tenant_key,
            employee_no=person.employee_no,
            display_name=person.name,
        )
        audit.record_security_event("access_provisioned", actor=actor, target_user=user)
    else:
        user = grant.user
    if identity_created:
        FeishuIdentity.objects.create(
            user=user,
            app_id=mapping.app_id,
            tenant_key=mapping.tenant.tenant_key,
            open_id=mapping.open_id,
            employee_no=person.employee_no,
            feishu_user_id=mapping.user_id or "",
            union_id=mapping.union_id or "",
        )
        audit.record_security_event("identity_bound", actor=actor, target_user=user)
    if link_created:
        link = UserPersonLink.objects.create(user=user, person=person, created_by=actor)
        audit.record_business_operation(
            actor=actor,
            action="person_link.created",
            object_type="person_link",
            object_id=link.pk,
            after=dict(user_id=user.pk, person_id=person.pk),
        )
    receipt = DirectoryAccountReceipt.objects.create(
        actor=actor,
        person=person,
        mapping=mapping,
        user=user,
        idempotency_key=data["idempotency_key"],
        request_digest=request_hash,
        account_created=created,
        identity_created=identity_created,
        link_created=link_created,
    )
    if created or identity_created or link_created:
        advance_authorization_revision()
    return receipt
