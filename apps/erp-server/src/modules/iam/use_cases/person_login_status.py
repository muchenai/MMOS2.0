"""Minimal scoped login projection; no account or external identifiers escape IAM."""

from collections import defaultdict

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from modules.hr.models import Person

from ..models import FeishuIdentity, LoginGrant, UserPersonLink
from ..types import OrganizationObjectScope
from .business_authorization import business_authorization_summary
from .lifecycle_access import access_ended_person_ids


def person_login_states(actor, person_ids: list[int]) -> dict[int, str]:
    states = dict.fromkeys(person_ids, "RESTRICTED")
    context = business_authorization_summary(actor)
    scope = context["read_scopes"].get("hr.view_people", OrganizationObjectScope())
    people = list(Person.objects.filter(scope.people_filter(), pk__in=person_ids))
    if not people:
        return states
    ids = [person.pk for person in people]
    numbers = [person.employee_no for person in people if person.employee_no]
    links = list(UserPersonLink.objects.filter(person_id__in=ids).select_related("user"))
    by_person = {link.person_id: link for link in links}
    grants = list(
        LoginGrant.objects.filter(
            Q(user_id__in=[link.user_id for link in links])
            | Q(employee_no__in=numbers, tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS)
        ).select_related("user")
    )
    by_user = {grant.user_id: grant for grant in grants}
    by_number = defaultdict(list)
    for grant in grants:
        by_number[grant.employee_no].append(grant)
    user_ids = set(by_user) | {link.user_id for link in links}
    linked_people = dict(
        UserPersonLink.objects.filter(user_id__in=user_ids).values_list("user_id", "person_id")
    )
    identities = defaultdict(list)
    identities_by_user = defaultdict(list)
    for identity in FeishuIdentity.objects.filter(
        Q(user_id__in=user_ids) | Q(employee_no__in=numbers), app_id=settings.FEISHU_CLIENT_ID
    ):
        identities[identity.employee_no].append(identity)
        identities_by_user[identity.user_id].append(identity)
    restricted_users = set(grant.user_id for grant in grants if grant.user.is_integration_principal)
    # Presence of a historical restricted grant also forbids interactive login.
    from ..models import IntegrationAuthorityGrant

    restricted_users.update(
        IntegrationAuthorityGrant.objects.filter(principal_id__in=user_ids).values_list(
            "principal_id", flat=True
        )
    )
    ended = set(access_ended_person_ids(timezone.now()).filter(person_id__in=ids))
    for person in people:
        link = by_person.get(person.pk)
        matches = by_number.get(person.employee_no, [])
        grant = by_user.get(link.user_id) if link else matches[0] if len(matches) == 1 else None
        identity_rows = (
            identities_by_user.get(grant.user_id, [])
            if grant
            else identities.get(person.employee_no, [])
        )
        if not grant and not link and not matches and not identity_rows:
            states[person.pk] = "NOT_PROVISIONED"
            continue
        if (
            not grant
            or len(matches) != 1
            or not link
            or link.user_id != grant.user_id
            or linked_people.get(grant.user_id) != person.pk
            or grant.employee_no != person.employee_no
            or grant.tenant_key not in settings.FEISHU_ALLOWED_TENANT_KEYS
            or grant.user_id in restricted_users
            or len(identity_rows) != 1
            or identity_rows[0].user_id != grant.user_id
            or identity_rows[0].employee_no != person.employee_no
            or identity_rows[0].tenant_key != grant.tenant_key
            or any(row.user_id != grant.user_id for row in identities.get(person.employee_no, []))
        ):
            states[person.pk] = "CONFLICT"
        elif (
            not grant.is_active
            or not grant.user.is_active
            or not identity_rows[0].is_active
            or person.pk in ended
            or person.status != "ACTIVE"
            or person.person_type != "INTERNAL"
        ):
            states[person.pk] = "DISABLED"
        else:
            states[person.pk] = "ENABLED"
    return states
