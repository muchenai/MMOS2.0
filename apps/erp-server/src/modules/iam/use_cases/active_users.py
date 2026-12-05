"""One fresh user row per read scope, shared by every module's actor check."""

from django.db import DEFAULT_DB_ALIAS
from django.db.models import Exists, OuterRef
from django.utils import timezone

from ..models import User
from ..read_scope import memoized_shared_read
from .lifecycle_access import access_ended_user_ids, linked_person_blocked_user_ids

_FIELDS = tuple(field.attname for field in User._meta.concrete_fields)


@memoized_shared_read
def _user_row(user_id):
    """Column values plus the lifecycle facts every actor check filters on; None if absent."""
    if user_id is None:
        return None
    now = timezone.now()
    return (
        User.objects.filter(pk=user_id)
        .annotate(
            _has_authorities=Exists(
                User.objects.filter(pk=OuterRef("pk"), integration_authorities__isnull=False)
            ),
            _access_ended=Exists(access_ended_user_ids(now).filter(pk=OuterRef("pk"))),
            _person_blocked=Exists(
                linked_person_blocked_user_ids(now).filter(user_id=OuterRef("pk"))
            ),
        )
        .values_list(*_FIELDS, "_has_authorities", "_access_ended", "_person_blocked")
        .first()
    )


def user_access_ended(user_id):
    row = _user_row(user_id)
    return bool(row and row[-2])


def user_person_blocked(user_id):
    row = _user_row(user_id)
    return bool(row and row[-1])


def active_user(actor, *, exclude_authorities=True, exclude_access_ended=False):
    """Fresh active, non-integration user for ``actor`` (a user or user id) or None.

    Same result as filtering ``User`` on is_active / is_integration_principal, optionally
    ``integration_authorities__isnull=True`` and excluding ``access_ended_user_ids(now)``
    plus linked inactive/non-employed Person rows.
    Within a read scope the row is read once; every call still gets its own instance, so
    no permission cache or attribute change leaks between callers.
    """
    user_id = actor if type(actor) is int else getattr(actor, "pk", None)
    row = _user_row(user_id)
    if row is None:
        return None
    *values, has_authorities, access_ended, person_blocked = row
    user = User.from_db(DEFAULT_DB_ALIAS, _FIELDS, values)
    if not user.is_active or user.is_integration_principal:
        return None
    if exclude_authorities and has_authorities:
        return None
    if exclude_access_ended and (access_ended or person_blocked):
        return None
    return user
