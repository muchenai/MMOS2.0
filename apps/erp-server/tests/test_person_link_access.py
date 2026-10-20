"""Identity display never becomes a login grant or a scope bypass."""

from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from ninja.errors import HttpError

from granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from modules.hr.models import Person
from modules.iam import services as iam
from modules.iam.models import FeishuIdentity, LoginGrant, PermissionScope, User
from modules.integration import services
from modules.integration.models import FeishuPersonMapping, FeishuSyncConfig, FeishuTenant
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db


@pytest.fixture
def link_case(settings):
    # API transaction tests flush migration definitions; restore only catalog
    # definitions, while every actor grant remains explicit below.
    from django.contrib.auth.models import Permission
    from django.contrib.contenttypes.models import ContentType

    from modules.iam.permission_catalog import BUSINESS_CATALOG
    from modules.integration.models import IntegrationSyncBatch

    content_type = ContentType.objects.get_for_model(IntegrationSyncBatch)
    for code, definition in BUSINESS_CATALOG.items():
        if code.startswith("integration."):
            Permission.objects.get_or_create(
                content_type=content_type,
                codename=code.split(".", 1)[1],
                defaults={"name": definition.name},
            )
    activate_granular_permissions()
    reader, reader_person = create_ready_actor(settings, suffix="link-reader")
    company = attach_company_fixture(reader_person)
    disabled_user, disabled_person = create_ready_actor(settings, suffix="link-disabled")
    attach_company_fixture(disabled_person)
    LoginGrant.objects.filter(user=disabled_user).update(is_active=False)
    settings.FEISHU_HR_APP_ID = "hr-tests"
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    tenant = FeishuTenant.objects.create(tenant_key="test-tenant")
    login = FeishuSyncConfig.objects.create(
        app_id="granular-tests", tenant=tenant, company=company, read_enabled=True
    )
    hr = FeishuSyncConfig.objects.create(
        app_id="hr-tests", tenant=tenant, company=company, read_enabled=True
    )
    visible = Person.objects.create(company=company, name="Visible", employee_no="LINK-001")
    hidden = Person.objects.create(company=company, name="Hidden", employee_no="LINK-002")
    mapping = FeishuPersonMapping.objects.create(
        app_id=hr.app_id,
        tenant=tenant,
        person=visible,
        open_id="hr-open-secret",
        user_id="stable-secret",
        union_id="union-secret",
        employee_no_snapshot=visible.employee_no,
    )
    grant_operation(reader_person, "hr.view_people")
    grant_operation(reader_person, "integration.view_sync")
    return SimpleNamespace(
        reader=reader,
        reader_person=reader_person,
        company=company,
        tenant=tenant,
        login=login,
        hr=hr,
        visible_person=visible,
        hidden_person=hidden,
        hr_only_person=visible,
        mapping=mapping,
        disabled_person=disabled_person,
    )


def test_hr_mapping_does_not_enable_login(link_case):
    row = services.person_link_status(link_case.reader, link_case.hr_only_person.pk)
    # Legacy rows have no reliable verification timestamp (controller ruling).
    assert row["links"]["hr"]["state"] == "REVIEW_REQUIRED"
    assert row["links"]["hr"]["verified_at"] is None
    assert row["links"]["login"]["state"] == "UNLINKED"
    assert row["login_access"] == "NOT_PROVISIONED"
    assert not row["can_preview"] and not row["can_confirm"]


def test_raw_external_ids_require_per_person_mapping_permission(link_case):
    c = link_case
    row = services.person_link_status(c.reader, c.visible_person.pk)
    assert "hr-open-secret" not in repr(row)
    assert "stable-secret" not in repr(row)
    grant = grant_operation(c.reader_person, "integration.manage_mapping", "people")
    grant.people.add(c.visible_person)
    row = services.person_link_status(c.reader, c.visible_person.pk)
    assert row["links"]["hr"]["technical"]["open_id"] == "hr-open-secret"
    assert "user_id" not in row  # account identifiers are not part of minimal IAM state


def test_scope_precedes_pagination(link_case):
    c = link_case
    PermissionScope.objects.filter(
        person=c.reader_person, permission__codename="view_sync"
    ).delete()
    grant = grant_operation(c.reader_person, "integration.view_sync", "people")
    grant.people.add(c.visible_person)
    result = services.person_link_people(c.reader, limit=1)
    assert result["count"] == 1
    assert result["items"][0]["person_id"] == c.visible_person.pk
    assert services.person_link_people(c.reader, q="Hidden")["count"] == 0
    for person_id in (c.hidden_person.pk, 999999):
        with pytest.raises(Http404):
            services.person_link_status(c.reader, person_id)


def test_denies_apply_to_both_read_ranges(link_case):
    c = link_case
    for code, person in (
        ("hr.view_people", c.visible_person),
        ("integration.view_sync", c.hidden_person),
    ):
        grant = grant_operation(c.reader_person, code, "people", effect="deny")
        grant.people.add(person)
    result = services.person_link_people(c.reader)
    assert {row["person_id"] for row in result["items"]} == {
        c.reader_person.pk,
        c.disabled_person.pk,
    }
    assert result["count"] == 2


def test_minimal_login_status_does_not_require_account_admin(link_case):
    c = link_case
    assert iam.person_login_states(
        c.reader, [c.reader_person.pk, c.visible_person.pk, c.disabled_person.pk]
    ) == {
        c.reader_person.pk: "ENABLED",
        c.visible_person.pk: "NOT_PROVISIONED",
        c.disabled_person.pk: "DISABLED",
    }


def test_iam_restricts_hidden_people_even_for_account_admin(link_case):
    c = link_case
    PermissionScope.objects.filter(
        person=c.reader_person, permission__codename="view_people"
    ).delete()
    grant_operation(c.reader_person, "iam.manage_person_links")
    assert iam.person_login_states(c.reader, [c.visible_person.pk, 999999]) == {
        c.visible_person.pk: "RESTRICTED",
        999999: "RESTRICTED",
    }


@pytest.mark.parametrize("change", ["employee", "identity", "tenant", "principal"])
def test_inconsistent_login_identity_is_conflict(link_case, change):
    c = link_case
    if change == "employee":
        LoginGrant.objects.filter(user=c.reader).update(employee_no="WRONG")
    elif change == "identity":
        FeishuIdentity.objects.filter(user=c.reader).update(employee_no="WRONG")
    elif change == "tenant":
        LoginGrant.objects.filter(user=c.reader).update(tenant_key="not-allowed")
    else:
        # A different actor keeps read authorization after target becomes restricted.
        User.objects.filter(pk=c.reader.pk).update(is_integration_principal=True, password="!x")
    admin = User.objects.create(username="state-admin", is_superuser=True)
    assert iam.person_login_states(admin, [c.reader_person.pk])[c.reader_person.pk] == "CONFLICT"


def test_action_flags_require_intersected_write_scopes(link_case):
    c = link_case
    grant_operation(c.reader_person, "integration.preview_sync")
    grant_operation(c.reader_person, "integration.manage_mapping")
    edit = grant_operation(c.reader_person, "hr.edit_person", "people")
    edit.people.add(c.visible_person)
    assert services.person_link_status(c.reader, c.visible_person.pk)["can_confirm"]
    row = services.person_link_status(c.reader, c.hidden_person.pk)
    assert row["can_preview"] and not row["can_confirm"]


@pytest.mark.parametrize("change", ["read_disabled", "tenant", "company", "profile"])
def test_unusable_hr_config_is_explicit_and_does_not_expand_old_selector(
    link_case, settings, change
):
    from modules.integration.use_cases.sync_access import current_configs

    c = link_case
    assert list(current_configs().values_list("pk", flat=True)) == [c.login.pk]
    if change == "read_disabled":
        FeishuSyncConfig.objects.filter(pk=c.hr.pk).update(read_enabled=False)
    elif change == "tenant":
        FeishuTenant.objects.filter(pk=c.tenant.pk).update(status="INACTIVE")
    elif change == "company":
        Organization.objects.filter(pk=c.company.pk).update(status="INACTIVE")
    else:
        settings.FEISHU_HR_APP_ID = ""
    row = services.person_link_status(c.reader, c.visible_person.pk)
    assert row["links"]["hr"]["state"] == "CONFIG_UNAVAILABLE"
    assert row["links"]["hr"]["verified_at"] is None


def test_restricted_integration_actor_cannot_enter_interactive_queries(link_case):
    actor = User.objects.create(username="machine", is_integration_principal=True, password="!x")
    with pytest.raises(PermissionDenied):
        services.person_link_people(actor)
    assert iam.person_login_states(actor, [link_case.visible_person.pk]) == {
        link_case.visible_person.pk: "RESTRICTED",
    }


def test_state_filter_and_search_precede_count_and_pagination(link_case):
    c = link_case
    result = services.person_link_people(c.reader, q="LINK", hr_state="REVIEW_REQUIRED", limit=1)
    assert result["count"] == 1
    assert result["items"][0]["person_id"] == c.visible_person.pk
    result = services.person_link_people(c.reader, login_state="UNLINKED", hr_state="UNLINKED")
    assert c.visible_person.pk not in {row["person_id"] for row in result["items"]}


def test_query_count_does_not_grow_with_page_size(link_case):
    c = link_case
    Person.objects.bulk_create(
        [
            Person(company=c.company, employee_no=f"BULK-{index}", name="Batch")
            for index in range(20)
        ]
    )
    with CaptureQueriesContext(connection) as one:
        services.person_link_people(c.reader, limit=1)
    with CaptureQueriesContext(connection) as twenty:
        result = services.person_link_people(c.reader, limit=20)
    assert len(result["items"]) == 20
    assert len(twenty) <= len(one) + 2


def test_extra_inconsistent_current_app_identity_is_conflict(link_case):
    c = link_case
    FeishuIdentity.objects.create(
        user=c.reader,
        app_id="granular-tests",
        tenant_key="other-tenant",
        open_id="other-open",
        employee_no="OTHER-EMPLOYEE",
    )
    assert iam.person_login_states(c.reader, [c.reader_person.pk]) == {
        c.reader_person.pk: "CONFLICT",
    }


def test_grant_without_person_binding_is_conflict(link_case):
    c = link_case
    user = User.objects.create(username="grant-only")
    LoginGrant.objects.create(
        user=user,
        employee_no=c.visible_person.employee_no,
        tenant_key="test-tenant",
        display_name="Grant Only",
    )
    assert iam.person_login_states(c.reader, [c.visible_person.pk]) == {
        c.visible_person.pk: "CONFLICT",
    }


def test_mapping_snapshot_mismatch_has_actionable_safe_reason(link_case):
    c = link_case
    FeishuPersonMapping.objects.filter(pk=c.mapping.pk).update(employee_no_snapshot="WRONG")
    link = services.person_link_status(c.reader, c.visible_person.pk)["links"]["hr"]
    assert link["state"] == "REVIEW_REQUIRED"
    assert "工号" in link["reason"]
    assert "WRONG" not in repr(link)


def test_different_company_mapping_is_unavailable(link_case):
    c = link_case
    other = Organization.objects.create(
        organization_type="COMPANY",
        organization_code="foreign-company",
        organization_name="Other Company",
    )
    foreign = Person.objects.create(company=other, employee_no="FOREIGN", name="Foreign")
    # Global read remains possible, but ambiguous company structure blocks linking.
    PermissionScope.objects.filter(person=c.reader_person).delete()
    grant_operation(c.reader_person, "hr.view_people")
    grant_operation(c.reader_person, "integration.view_sync")
    row = services.person_link_status(c.reader, foreign.pk)
    assert row["links"]["hr"]["state"] == "CONFIG_UNAVAILABLE"
    assert not row["can_preview"] and not row["can_confirm"]


def test_authorization_changes_are_observed_between_reads(link_case):
    c = link_case
    assert (
        services.person_link_status(c.reader, c.visible_person.pk)["person_id"]
        == c.visible_person.pk
    )
    PermissionScope.objects.filter(
        person=c.reader_person, permission__codename="view_sync"
    ).delete()
    with pytest.raises(PermissionDenied):
        services.person_link_status(c.reader, c.visible_person.pk)


@pytest.mark.parametrize(
    "data",
    [
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
        {"offset": True},
        {"q": None},
        {"login_state": "ENABLED"},
        {"login_state": []},
        {"hr_state": []},
    ],
)
def test_invalid_filters_are_rejected_as_validation_errors(link_case, data):
    with pytest.raises(HttpError) as error:
        services.person_link_people(link_case.reader, **data)
    assert error.value.status_code == 422
