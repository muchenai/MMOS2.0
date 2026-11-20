"""Encrypted, whole-external-registry identity resolution. No roster mutation."""

import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import transaction
from django.views.decorators.debug import sensitive_variables

from modules.organization.services import lock_structure_mutation

from ..models import ExternalWorkSubject, PartTimeIdentity


def _keys():
    ring = getattr(settings, "PART_TIME_IDENTITY_ENCRYPTION_KEYS", {})
    active = getattr(settings, "PART_TIME_IDENTITY_ACTIVE_KEY", "")
    lookup = getattr(settings, "PART_TIME_IDENTITY_LOOKUP_KEY", "")
    if (
        not isinstance(ring, dict)
        or active not in ring
        or not isinstance(lookup, str)
        or len(lookup) < 32
    ):
        raise ValueError("identity_keys_unavailable")
    try:
        ciphers = {
            version: Fernet(key.encode() if isinstance(key, str) else key)
            for version, key in ring.items()
        }
    except (ValueError, TypeError):
        raise ValueError("identity_keys_unavailable") from None
    return ciphers, active, lookup.encode()


@sensitive_variables()
def protect_identity(value):
    ring, active, lookup = _keys()
    return (
        ring[active].encrypt(value.encode()).decode(),
        active,
        hmac.new(lookup, value.encode(), hashlib.sha256).hexdigest(),
        "*" * min(max(len(value) - 4, 4), 16) + (value[-4:] if len(value) > 4 else ""),
    )


@sensitive_variables()
def reveal_identity(ciphertext, version):
    ring, _, _ = _keys()
    try:
        return ring[version].decrypt(ciphertext.encode()).decode()
    except (KeyError, InvalidToken, UnicodeError):
        raise ValueError("identity_key_unavailable") from None


def canonical_subject(subject):
    seen = set()
    while subject.merged_into_id:
        if subject.pk in seen:
            raise ValueError("identity_merge_conflict")
        seen.add(subject.pk)
        subject = ExternalWorkSubject.objects.get(pk=subject.merged_into_id)
    if subject.identity_status == "MERGED":
        raise ValueError("identity_merge_conflict")
    return subject


@transaction.atomic
@sensitive_variables()
def validate_identity_integrity(value, *, persisted_digest=None):
    lock_structure_mutation()
    current_digest = protect_identity(value)[2]
    for existing in PartTimeIdentity.objects.all():
        actual = protect_identity(
            reveal_identity(existing.identity_ciphertext, existing.identity_key_version)
        )[2]
        if not hmac.compare_digest(actual, existing.identity_digest):
            raise ValueError("identity_lookup_key_changed")
    if persisted_digest is not None and not hmac.compare_digest(current_digest, persisted_digest):
        raise ValueError("identity_line_digest_mismatch")
    return current_digest


@transaction.atomic
@sensitive_variables()
def bind_identity(subject, value):
    validate_identity_integrity(value)
    protected = protect_identity(value)
    candidates = []
    for existing in PartTimeIdentity.objects.select_related("subject"):
        if canonical_subject(existing.subject).pk == subject.pk:
            candidates.append(existing)
    if candidates:
        if any(row.identity_digest != protected[2] for row in candidates):
            raise ValueError("identity_conflict")
        return
    PartTimeIdentity.objects.create(
        subject=subject,
        identity_ciphertext=protected[0],
        identity_key_version=protected[1],
        identity_digest=protected[2],
        identity_mask=protected[3],
    )


@transaction.atomic
@sensitive_variables()
def resolve_identity(name, value, *, complete, ambiguous):
    lock_structure_mutation()
    current_digest = validate_identity_integrity(value)
    exact = (
        PartTimeIdentity.objects.select_related("subject")
        .filter(identity_digest=current_digest)
        .first()
    )
    if exact:
        target = canonical_subject(exact.subject)
        if any(
            canonical_subject(row.subject).pk == target.pk and row.identity_digest != current_digest
            for row in PartTimeIdentity.objects.select_related("subject")
        ):
            return None
        return target
    if not complete or ambiguous:
        return None
    targets = {}
    for candidate in ExternalWorkSubject.objects.filter(display_name=name):
        target = canonical_subject(candidate)
        targets[target.pk] = target
    if len(targets) > 1:
        return None
    if targets:
        target = next(iter(targets.values()))
        try:
            bind_identity(target, value)
        except ValueError:
            return None
        return target
    from ..services import create_external_subject

    target = create_external_subject(name, source_system="PART_TIME_SETTLEMENT")
    bind_identity(target, value)
    return target
