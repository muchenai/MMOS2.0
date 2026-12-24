"""The only write path for FeishuPersonMapping.

Callers own authorization, source verification and any extra preconditions. This module
always enforces the same-app login identity invariant, optimistic versioning and audit.
"""

import hashlib
import json

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from ninja.errors import HttpError

from modules.audit import services as audit
from modules.iam.models import FeishuIdentity, UserPersonLink

from ..models import FeishuPersonMapping


class PersonMappingConflict(HttpError):
    """HTTP-compatible error with a stable code for callers that report their own reasons."""

    def __init__(self, status_code, message, code):
        super().__init__(status_code, message)
        self.code = code


# Codes raised when the mapping disagrees with an existing same-app login identity.
IDENTITY_CONFLICT_CODES = frozenset(
    {"identity_mismatch", "stable_id_mismatch", "identity_linked_elsewhere"}
)


def person_mapping_audit_snapshot(row):
    identifiers = dict(
        open_id=row.open_id,
        user_id=row.user_id,
        union_id=row.union_id,
        employee_no=row.employee_no_snapshot,
    )
    fingerprint = hashlib.sha256(
        json.dumps(identifiers, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()
    return dict(
        kind="person",
        target_id=row.person_id,
        version=row.version,
        external_fingerprint=fingerprint,
    )


def validate_person_mapping_identity(config, person, data):
    """The mapping must agree with every same-app login identity of this person."""
    linked_users = UserPersonLink.objects.filter(person=person).values("user_id")
    identities = FeishuIdentity.objects.filter(
        app_id=config.app_id, tenant_key=config.tenant.tenant_key
    )
    own = identities.filter(Q(user_id__in=linked_users) | Q(employee_no=person.employee_no))
    if (
        own.exclude(open_id=data["open_id"]).exists()
        or identities.filter(open_id=data["open_id"])
        .exclude(employee_no=person.employee_no)
        .exists()
    ):
        raise PersonMappingConflict(
            409, "现有登录身份与人员映射不一致，请人工核实", "identity_mismatch"
        )
    for field, identity_field in (("user_id", "feishu_user_id"), ("union_id", "union_id")):
        value = data[field]
        if value and (
            own.exclude(**{identity_field: ""}).exclude(**{identity_field: value}).exists()
            or identities.filter(**{identity_field: value})
            .exclude(open_id=data["open_id"])
            .exists()
        ):
            raise PersonMappingConflict(
                409, "飞书稳定标识与现有登录身份不一致，请人工核实", "stable_id_mismatch"
            )
    if (
        UserPersonLink.objects.filter(
            user_id__in=identities.filter(open_id=data["open_id"]).values("user_id")
        )
        .exclude(person=person)
        .exists()
    ):
        raise PersonMappingConflict(409, "现有登录身份已关联其他人员", "identity_linked_elsewhere")


@transaction.atomic
def upsert_person_mapping(
    actor,
    config,
    person,
    *,
    open_id,
    user_id,
    union_id,
    expected_version,
    action="feishu_mapping.saved",
    reason="",
):
    """Create (expected_version=None) or replace the person's mapping for config's app/tenant.

    Runs in its own savepoint, so a caller that catches PersonMappingConflict keeps a usable
    transaction and nothing from the failed attempt remains.
    """
    data = {"open_id": open_id, "user_id": user_id, "union_id": union_id}
    validate_person_mapping_identity(config, person, data)
    row = (
        FeishuPersonMapping.objects.select_for_update()
        .filter(app_id=config.app_id, tenant=config.tenant, person=person)
        .first()
    )
    before = {} if row is None else person_mapping_audit_snapshot(row)
    if row is None:
        if expected_version is not None:
            raise PersonMappingConflict(409, "映射不存在", "mapping_missing")
        row = FeishuPersonMapping(app_id=config.app_id, tenant=config.tenant, person=person)
    elif row.version != expected_version:
        raise PersonMappingConflict(409, "映射已变化，请重新读取", "mapping_changed")
    else:
        row.version += 1
    row.open_id, row.user_id, row.union_id = open_id, user_id, union_id
    row.employee_no_snapshot = person.employee_no
    try:
        with transaction.atomic():
            row.full_clean(validate_unique=False, validate_constraints=False)
            row.save()
    except IntegrityError:
        raise PersonMappingConflict(
            409, "外部人员 ID 已映射其他人员", "external_id_occupied"
        ) from None
    except ValidationError:
        raise PersonMappingConflict(422, "人员映射不合法", "mapping_invalid") from None
    audit.record_business_operation(
        actor=actor,
        action=action,
        object_type="feishu_person_mapping",
        object_id=row.pk,
        before=before,
        after=person_mapping_audit_snapshot(row),
        reason=reason,
    )
    return row
