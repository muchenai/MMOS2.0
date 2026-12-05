"""First-release diagnosis capability: fresh interactive superusers only."""

from django.core.exceptions import PermissionDenied

from ..models import User
from .business_authorization import interactive_user


def require_permission_diagnosis(evaluator):
    if not isinstance(evaluator, User) or not evaluator.pk or evaluator._state.adding:
        raise PermissionDenied
    user = interactive_user(evaluator)
    if user is None or not user.is_superuser:
        raise PermissionDenied
    return user


def can_diagnose_object_permissions(evaluator):
    try:
        require_permission_diagnosis(evaluator)
    except PermissionDenied:
        return False
    return True
