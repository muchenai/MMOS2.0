from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from modules.iam.models import IntegrationAuthorityGrant, User
from modules.iam.read_scope import read_scope
from modules.iam.services import active_user, person_access_ended
from modules.iam.use_cases.lifecycle_access import access_ended_user_ids
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db


@pytest.fixture
def users():
    normal = User.objects.create(username="active-normal")
    inactive = User.objects.create(username="active-inactive", is_active=False)
    principal = User(username="active-principal", is_integration_principal=True)
    principal.set_unusable_password()
    principal.save()
    authorized = User.objects.create(username="active-authorized")
    IntegrationAuthorityGrant.objects.create(
        principal=authorized,
        app_id="app",
        tenant_key="tenant",
        company=Organization.objects.create(
            organization_code="active-company",
            organization_name="合成公司",
            organization_type="COMPANY",
        ),
        operation="RESIGNATION",
        valid_until=timezone.now() + timedelta(days=1),
    )
    return [normal, inactive, principal, authorized]


def _original(actor, exclude_authorities, exclude_access_ended):
    """The filters the call sites used before they shared active_user."""
    query = User.objects.filter(
        pk=getattr(actor, "pk", None), is_active=True, is_integration_principal=False
    )
    if exclude_authorities:
        query = query.filter(integration_authorities__isnull=True)
    if exclude_access_ended:
        query = query.exclude(pk__in=access_ended_user_ids(timezone.now()))
    return query.first()


@pytest.mark.parametrize("scoped", [False, True])
@pytest.mark.parametrize("exclude_authorities", [False, True])
@pytest.mark.parametrize("exclude_access_ended", [False, True])
def test_active_user_matches_the_original_filters(
    users, scoped, exclude_authorities, exclude_access_ended
):
    def check():
        options = dict(
            exclude_authorities=exclude_authorities, exclude_access_ended=exclude_access_ended
        )
        for actor in [*users, None, User(pk=-1)]:
            expected = _original(actor, exclude_authorities, exclude_access_ended)
            got = active_user(actor, **options)
            assert (got and got.pk) == (expected and expected.pk), actor
            if expected:
                assert got.username == expected.username
                assert not got._state.adding and got._state.db == "default"
                assert active_user(expected.pk, **options).pk == expected.pk

    if scoped:
        with read_scope():
            check()
    else:
        check()


def test_scope_reads_the_row_once_but_hands_out_separate_instances(users):
    normal = users[0]
    with read_scope():
        with CaptureQueriesContext(connection) as queries:
            first = active_user(normal)
            second = active_user(normal, exclude_access_ended=True)
            assert not person_access_ended(normal.pk)
        assert len(queries) == 1
        assert first is not second and first.pk == second.pk
        first.first_name = "changed in memory"
        assert active_user(normal).first_name == normal.first_name


def test_a_write_in_the_scope_is_seen_by_the_next_lookup(users):
    normal = users[0]
    with read_scope():
        assert active_user(normal)
        User.objects.filter(pk=normal.pk).update(is_active=False)
        assert active_user(normal) is None
