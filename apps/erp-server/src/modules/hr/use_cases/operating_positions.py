"""Narrow current-position projection for already-authorized domain computations."""

from ninja.errors import HttpError

from ..models import Person


def operating_position_projection(person_ids):
    """Internal only: caller must restrict IDs to its authorized project facts.

    No compensation, directory status or other personnel details are returned.
    Current position intentionally reproduces the frozen live-role lookup.
    """
    ids = tuple(set(person_ids))
    if len(ids) > 5000 or any(type(value) is not int or value <= 0 for value in ids):
        raise HttpError(422, "人员计算投影范围不合法")
    return {
        row.pk: {
            "person_id": row.pk,
            "person_type": row.person_type,
            "position_id": row.position_id,
            "position_name": row.position.position_name if row.position_id else None,
            "company_id": row.company_id,
        }
        for row in Person.objects.filter(pk__in=ids).select_related("position")
    }
