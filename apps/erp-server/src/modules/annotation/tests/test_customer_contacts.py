"""Customer contact ownership, immutable history and visit privacy regressions."""

from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.annotation import models
from modules.annotation.use_cases import customer_contacts as domain
from modules.audit.models import BusinessOperation
from modules.iam.models import User


@pytest.fixture
def contacts(db, settings):
    actor = User.objects.create(username="contacts-admin", is_superuser=True)
    customer = models.Customer.objects.create(customer_code="CC1", customer_name="客户一")
    other = models.Customer.objects.create(customer_code="CC2", customer_name="客户二")
    company = models.CustomerCompany.objects.create(
        customer=customer,
        company_code="CO1",
        short_name="公司一",
        full_name="公司一",
        taxpayer_id="T1",
    )
    other_company = models.CustomerCompany.objects.create(
        customer=other,
        company_code="CO2",
        short_name="公司二",
        full_name="公司二",
        taxpayer_id="T2",
    )
    pm, person = create_ready_actor(settings, suffix="contact-pm")
    requirement = models.ProjectRequirement.objects.create(customer=customer, is_legacy=False)
    project = models.Project.objects.create(
        project_code="CP1",
        project_name="项目一",
        customer=customer,
        company=company,
        pm=person,
        is_legacy=False,
        requirement=requirement,
    )
    return SimpleNamespace(
        actor=actor,
        customer=customer,
        other=other,
        company=company,
        other_company=other_company,
        pm=pm,
        person=person,
        project=project,
    )


def add_contact(f, name="联系人", *, customer=None, key=None):
    return domain.create_customer_contact(
        f.actor,
        {
            "company_id": (f.other_company if customer == f.other else f.company).pk,
            "name": name,
            "idempotency_key": key or str(uuid4()),
        },
    )


def selection(*ids, version=0, customer_type=None):
    return {
        "version": version,
        "customer_type": customer_type,
        "customer_poc_ids": list(ids),
        "customer_pm_ids": [],
        "resource_bp_ids": [],
    }


def visit(f, contact_id, day, *, key=None):
    return domain.create_customer_visit(
        f.actor,
        contact_id,
        {
            "visit_date": day,
            "content": "本次沟通",
            "next_visit_ddl": "待定",
            "idempotency_key": key or str(uuid4()),
        },
    )


def test_contact_summaries_follow_visible_projects_and_visit_permission(contacts, settings):
    f = contacts
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_project", "self")
    contact = add_contact(f)
    empty = add_contact(f, "未关联")
    _, other_pm = create_ready_actor(settings, suffix="contact-other")
    other_project = models.Project.objects.create(
        project_code="CP2",
        project_name="不可见项目",
        customer=f.customer,
        is_legacy=False,
        pm=other_pm,
        requirement=models.ProjectRequirement.objects.create(customer=f.customer, is_legacy=False),
    )
    for project, role in [
        (f.project, "customer_poc"),
        (f.project, "customer_pm"),
        (other_project, "customer_poc"),
        (other_project, "resource_bp"),
    ]:
        models.ProjectCustomerContact.objects.create(
            project=project, contact_id=contact["id"], role=role
        )
    visit(f, contact["id"], "2026-10-20")
    visit(f, contact["id"], "2026-10-05")
    rows = {row["id"]: row for row in domain.customer_contacts(f.actor)["items"]}
    assert rows[contact["id"]]["project_count"] == 2
    assert rows[contact["id"]]["project_roles"] == list(domain.ROLES)
    assert rows[contact["id"]]["last_visit_date"] == date(2026, 10, 20)
    assert rows[empty["id"]]["project_count"] == 0
    assert rows[empty["id"]]["project_roles"] == []
    assert rows[empty["id"]]["last_visit_date"] is None
    own = domain.customer_contacts(f.pm)["items"][0]
    assert own["project_count"] == 1
    assert own["project_roles"] == ["customer_poc", "customer_pm"]
    assert own["last_visit_date"] is None
    assert own["can_view_visits"] is False
    assert domain.customer_contact_detail(f.pm, contact["id"]) == own

    # Dedicated customer-domain authority can see thin project relationships,
    # without receiving project financial access or visit authority.
    grant_operation(f.person, "annotation.manage_project_customers")
    assert domain.customer_contacts(f.pm)["items"][0]["project_count"] == 2
    assert domain.customer_contact_projects(f.pm, contact["id"])["count"] == 2


def test_trimmed_names_unique_within_customer_and_idempotency(contacts):
    f = contacts
    first = add_contact(f, "  同名  ", key="one")
    assert first["name"] == "同名"
    assert add_contact(f, "  同名  ", key="one")["id"] == first["id"]
    with pytest.raises(HttpError, match="同名"):
        add_contact(f, "同名")
    assert add_contact(f, "同名", customer=f.other)["id"] != first["id"]
    with pytest.raises(HttpError, match="幂等键"):
        add_contact(f, "另一个", key="one")
    with pytest.raises(HttpError):
        add_contact(f, "  ")
    assert models.CustomerContact.objects.count() == 2


@pytest.mark.parametrize(
    "method,target_id,status,reason",
    [
        ("patch", 6, 403, "PermissionDenied"),
        ("get", 10, 404, "Http404"),
    ],
)
def test_contact_failure_http_audit_keeps_requested_id(
    contacts, settings, client, method, target_id, status, reason
):
    from modules.iam.models import FeishuIdentity

    f = contacts
    activate_granular_permissions()
    grant_operation(f.person, "iam.access_finance")
    grant_operation(f.person, "annotation.view_project", "self")
    contact = models.CustomerContact.objects.create(
        pk=target_id, customer=f.customer, company=f.company, name="受限联系人姓名"
    )
    client.force_login(f.pm)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=f.pm).pk
    session["iam_auth_version"] = f.pm.auth_version
    session.save()
    url = f"/api/v1/annotation-projects/customer-contacts/{target_id}"
    response = (
        client.patch(
            url,
            {"version": 1, "name": "拒绝修改姓名", "company_id": f.company.pk},
            content_type="application/json",
        )
        if method == "patch"
        else client.get(url)
    )

    assert response.status_code == status
    contact.refresh_from_db()
    assert contact.name == "受限联系人姓名"
    assert contact.version == 1
    event = BusinessOperation.objects.filter(
        actor=f.pm,
        action="customer_contacts.denied" if method == "patch" else "customer_contacts.failed",
    ).get()
    assert event.reason == reason
    assert event.object_id == target_id
    assert event.after == {
        "operation": "update_customer_contact" if method == "patch" else "customer_contact_detail"
    }
    assert event.before == {}
    assert "受限联系人姓名" not in response.content.decode()


def test_contact_failure_audit_binds_keyword_id_without_using_payload_or_filters(contacts):
    f = contacts
    contact = add_contact(f)
    with pytest.raises(PermissionDenied):
        domain.update_customer_contact(
            actor=f.pm, contact_id=contact["id"], data={"version": 1, "name": "不能修改"}
        )
    event = BusinessOperation.objects.filter(action="customer_contacts.denied").latest("pk")
    assert event.object_id == contact["id"]

    with pytest.raises(HttpError):
        domain.customer_contacts(f.pm, customer_id=f.customer.pk, limit=0)
    assert (
        BusinessOperation.objects.filter(action="customer_contacts.failed").latest("pk").object_id
        == 0
    )


def test_visit_failure_audit_keeps_visit_target_id(contacts):
    f = contacts
    row = visit(f, add_contact(f)["id"], "2026-10-20")
    with pytest.raises(PermissionDenied):
        domain.customer_visit_history(f.pm, visit_id=row["id"])
    event = BusinessOperation.objects.filter(action="customer_contacts.denied").latest("pk")
    assert event.object_id == row["id"]


def test_contact_summary_queries_do_not_grow_per_contact(contacts):
    f = contacts
    rows = models.CustomerContact.objects.bulk_create(
        [models.CustomerContact(customer=f.customer, name=f"汇总联系人{i}") for i in range(20)]
    )
    models.ProjectCustomerContact.objects.bulk_create(
        [
            models.ProjectCustomerContact(project=f.project, contact=row, role="customer_pm")
            for row in rows
        ]
    )
    with CaptureQueriesContext(connection) as queries:
        result = domain.customer_contacts(f.actor, limit=20)
    assert len(result["items"]) == 20
    assert all(row["project_count"] == 1 for row in result["items"])
    for model in (models.ProjectCustomerContact, models.CustomerContactVisit):
        reads = [query for query in queries if f'FROM "{model._meta.db_table}"' in query["sql"]]
        assert len(reads) == 1


def test_visit_max_date_tracks_corrections_not_created_order(contacts):
    f = contacts
    contact = add_contact(f)
    assert domain.customer_visit_summary(f.actor, contact["id"]) == {"last_visit_date": None}
    visit(f, contact["id"], "2026-10-10")
    newest = visit(f, contact["id"], "2026-10-20", key="visit-two")
    assert visit(f, contact["id"], "2026-10-20", key="visit-two")["id"] == newest["id"]
    visit(f, contact["id"], "2026-10-05")
    assert domain.customer_visit_summary(f.actor, contact["id"])["last_visit_date"] == date(
        2026, 10, 20
    )
    changed = domain.update_customer_visit(
        f.actor,
        newest["id"],
        {
            "version": 1,
            "visit_date": "2026-10-08",
            "content": "更正",
            "next_visit_ddl": "搁置",
        },
    )
    assert changed["version"] == 2
    assert domain.customer_visit_summary(f.actor, contact["id"])["last_visit_date"] == date(
        2026, 10, 10
    )
    history = domain.customer_visit_history(f.actor, newest["id"])["items"]
    assert history[0].before["visit_date"] == "2026-10-20"
    assert history[0].after["content"] == "更正"
    assert models.CustomerContactVisit.objects.count() == 3


def test_same_day_distinct_visits_and_stale_edits(contacts):
    f = contacts
    contact = add_contact(f)
    first = visit(f, contact["id"], "2026-10-10")
    assert visit(f, contact["id"], "2026-10-10")["id"] != first["id"]
    data = {"version": 1, "visit_date": "2026-10-10", "content": "更正"}
    domain.update_customer_visit(f.actor, first["id"], data)
    domain.update_customer_visit(f.actor, first["id"], data)
    with pytest.raises(HttpError, match="已更新"):
        domain.update_customer_visit(f.actor, first["id"], {**data, "content": "过期覆盖"})
    assert models.CustomerContactVisitHistory.objects.count() == 1
    assert models.CustomerContactVisit.objects.get(pk=first["id"]).content == "更正"


def test_current_names_change_history_and_approval_names_freeze(contacts):
    f = contacts
    rows = [add_contact(f, f"联系人{i}") for i in range(3)]
    ids = [row["id"] for row in rows]
    application = models.ProjectInitiationRequest.objects.create(
        actor=f.actor,
        responsible_pm=f.person,
        snapshot={
            "company_id": f.company.pk,
            "customer_type": "DIRECT",
            "customer_poc_ids": ids + [ids[0]],
            "customer_pm_ids": [ids[0]],
            "resource_bp_ids": [ids[0]],
        },
    )
    domain.initialize_project_customer_information(f.actor, f.project, application)
    application.refresh_from_db()
    assert application.snapshot["customer_poc_ids"] == ids
    assert application.snapshot["customer_poc"][0]["name"] == "联系人0"
    domain.update_customer_contact(
        f.actor,
        ids[0],
        {
            "company_id": f.company.pk,
            "version": 1,
            "name": "改名",
        },
    )
    current = domain.project_customer_information(f.actor, f.project.pk)
    assert current["customer_poc"][0]["name"] == "改名"
    assert current["customer_pm_ids"] == [ids[0]]
    domain.update_project_customer_information(f.actor, f.project.pk, selection(version=1))
    domain.initialize_project_customer_information(f.actor, f.project, application)
    assert domain.project_customer_information(f.actor, f.project.pk)["customer_poc_ids"] == []
    application.refresh_from_db()
    assert application.snapshot["customer_poc"][0]["name"] == "联系人0"
    history = domain.project_customer_history(f.actor, f.project.pk)["items"]
    assert history[0].before["customer_poc"][0]["name"] == "改名"
    assert history[1].after["customer_poc"][0]["name"] == "联系人0"


@pytest.mark.parametrize("reference", ["application", "project", "history", "visit"])
def test_contact_move_protects_every_saved_reference(contacts, reference):
    f = contacts
    contact = add_contact(f)
    if reference == "application":
        application = models.ProjectInitiationRequest.objects.create(actor=f.actor)
        domain.sync_application_customer_references(
            application, {"customer_poc_ids": [contact["id"]]}
        )
        domain.sync_application_customer_references(application, {"customer_poc_ids": []})
    elif reference == "visit":
        visit(f, contact["id"], "2026-10-10")
    else:
        domain.update_project_customer_information(f.actor, f.project.pk, selection(contact["id"]))
        if reference == "history":
            domain.update_project_customer_information(f.actor, f.project.pk, selection(version=1))
    with pytest.raises(HttpError, match="业务引用"):
        domain.update_customer_contact(
            f.actor,
            contact["id"],
            {
                "company_id": f.other_company.pk,
                "name": contact["name"],
                "version": 1,
            },
        )
    assert models.CustomerContact.objects.get(pk=contact["id"]).customer_id == f.customer.pk


def test_unreferenced_move_allowed_and_stale_contact_edit_rejected(contacts):
    f = contacts
    contact = add_contact(f)
    moved = domain.update_customer_contact(
        f.actor,
        contact["id"],
        {
            "company_id": f.other_company.pk,
            "name": "迁移",
            "version": 1,
        },
    )
    assert moved["customer_id"] == f.other.pk
    with pytest.raises(HttpError, match="已更新"):
        domain.update_customer_contact(
            f.actor,
            contact["id"],
            {
                "company_id": f.company.pk,
                "name": "过期",
                "version": 1,
            },
        )


def test_bad_selection_atomic_and_project_optimistic_version(contacts):
    f = contacts
    contact = add_contact(f)
    foreign = add_contact(f, customer=f.other)
    domain.update_project_customer_information(f.actor, f.project.pk, selection(contact["id"]))
    with pytest.raises(HttpError):
        domain.update_project_customer_information(
            f.actor, f.project.pk, selection(foreign["id"], version=1)
        )
    with pytest.raises(HttpError, match="已更新"):
        domain.update_project_customer_information(f.actor, f.project.pk, selection(version=0))
    current = domain.project_customer_information(f.actor, f.project.pk)
    assert current["customer_poc_ids"] == [contact["id"]]
    assert current["version"] == 1
    assert models.ProjectCustomerHistory.objects.count() == 1


def test_pm_detail_access_depends_on_current_own_links_not_candidates(contacts):
    f = contacts
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_project", "self")
    grant_operation(f.person, "annotation.edit_project_basics", "self")
    contact = add_contact(f)
    options = domain.customer_contact_options(
        f.pm, customer_id=f.customer.pk, company_id=f.company.pk, project_id=f.project.pk
    )
    assert options["items"] == [{"id": contact["id"], "name": contact["name"]}]
    with pytest.raises(Http404):
        domain.customer_contact_detail(f.pm, contact["id"])
    domain.update_project_customer_information(f.pm, f.project.pk, selection(contact["id"]))
    assert domain.customer_contact_detail(f.pm, contact["id"])["id"] == contact["id"]
    domain.update_project_customer_information(f.pm, f.project.pk, selection(version=1))
    with pytest.raises(Http404):
        domain.customer_contact_detail(f.pm, contact["id"])
    assert domain.project_customer_history(f.pm, f.project.pk)["count"] == 2


def test_contacts_and_project_authority_do_not_grant_visits(contacts):
    f = contacts
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_customer_contacts")
    grant_operation(f.person, "annotation.manage_project_customers")
    contact = add_contact(f)
    entry = visit(f, contact["id"], "2026-10-10")
    assert domain.customer_contact_detail(f.pm, contact["id"])["can_view_visits"] is False
    assert (
        domain.customer_projects(f.pm, customer_id=f.customer.pk, company_id=f.company.pk)["count"]
        == 1
    )
    for function, object_id in [
        (domain.customer_visits, contact["id"]),
        (domain.customer_visit_summary, contact["id"]),
        (domain.customer_visit_history, entry["id"]),
    ]:
        with pytest.raises(PermissionDenied):
            function(f.pm, object_id)
    with pytest.raises(PermissionDenied):
        domain.create_customer_visit(
            f.pm,
            contact["id"],
            {
                "visit_date": "2026-10-10",
                "content": "不得保存",
                "idempotency_key": "denied",
            },
        )
    assert (
        BusinessOperation.objects.filter(action="customer_contacts.denied", actor=f.pm).count() == 4
    )
    assert "本次沟通" not in str(list(BusinessOperation.objects.values("before", "after")))


@pytest.mark.parametrize("contacts_read", [True, False])
@pytest.mark.parametrize("visits_read", [True, False])
def test_visit_ledger_has_independent_scope_and_no_contact_directory(
    contacts, settings, contacts_read, visits_read
):
    f = contacts
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="visit-reader")
    if contacts_read:
        grant_operation(person, "annotation.view_customer_contacts")
    if visits_read:
        grant_operation(person, "annotation.view_customer_visits")
    contact = add_contact(f, "甲联系人")
    entry = visit(f, contact["id"], "2026-12-11")
    visit(f, add_contact(f, customer=f.other)["id"], "2026-12-12")
    assert domain.customer_contacts(actor, customer_id=f.customer.pk)["count"] == int(contacts_read)
    with pytest.raises(PermissionDenied):
        domain.customer_visit_contact_options(actor, f.customer.pk, f.company.pk)
    if not visits_read:
        with pytest.raises(PermissionDenied):
            domain.customer_visit_ledger(actor, f.customer.pk)
        return
    page = domain.customer_visit_ledger(actor, f.customer.pk)
    assert page["count"] == 1
    row = page["items"][0]
    assert row["id"] == entry["id"] and row["content"] == "本次沟通"
    assert row["contact_name"] == ("甲联系人" if contacts_read else None)
    assert "contact_id" not in row and "taxpayer_id" not in row["company_snapshot"]
    with pytest.raises(PermissionDenied):
        domain.update_customer_visit(actor, entry["id"], {})
    grant_operation(person, "annotation.view_customer_visits", effect="deny")
    with pytest.raises(PermissionDenied):
        domain.customer_visit_ledger(actor, f.customer.pk)


def test_visit_manager_uses_only_scoped_candidates_and_keeps_historical_subject(contacts, settings):
    from modules.annotation import cli_customers

    f = contacts
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="visit-manager")
    grant_operation(person, "annotation.view_customer_visits")
    grant_operation(person, "annotation.manage_customer_visits")
    first = add_contact(f, "候选甲")
    second = models.CustomerCompany.objects.create(
        customer=f.customer,
        company_code="CO3",
        short_name="主体乙",
        full_name="主体乙",
        taxpayer_id="T3",
    )
    other = domain.create_customer_contact(
        f.actor, {"company_id": second.pk, "name": "候选乙", "idempotency_key": "second"}
    )
    visit(f, other["id"], "2026-12-12")
    scoped = {"customer_id": f.customer.pk, "company_id": f.company.pk}
    assert domain.customer_visit_contact_options(actor, **scoped, search="甲") == {
        "count": 1,
        "items": [{"id": first["id"], "name": "候选甲"}],
    }
    with pytest.raises(Http404):
        domain.customer_contact_detail(actor, first["id"])
    with pytest.raises(PermissionDenied):
        domain.update_customer_contact(actor, first["id"], {})
    with pytest.raises(HttpError, match="不一致"):
        domain.customer_visit_ledger(actor, f.customer.pk, company_id=f.other_company.pk)
    with pytest.raises(HttpError, match="不一致"):
        domain.customer_visit_contact_options(actor, f.customer.pk, f.other_company.pk)
    data = {"visit_date": "2026-12-11", "content": "甲拜访", "idempotency_key": "new-visit"}
    with pytest.raises(HttpError, match="不一致"):
        domain.create_customer_visit(actor, other["id"], data, **scoped)
    entry = domain.create_customer_visit(actor, first["id"], data, **scoped)
    reference, replayed = cli_customers.cli_write(
        actor, "customer-contact.visits.create", {**scoped, "contact_id": first["id"], **data}
    )
    assert replayed["id"] == entry["id"]
    assert (
        cli_customers.cli_write_result(actor, "customer-contact.visits.create", reference) == entry
    )
    domain.update_customer_visit(
        actor, entry["id"], {"version": 1, "visit_date": "2026-12-11", "content": "已更正"}
    )
    f.company.short_name = "新名"
    f.company.save(update_fields=["short_name"])
    filtered = domain.customer_visit_ledger(actor, **scoped)
    assert filtered["count"] == 1
    assert filtered["items"][0]["company_snapshot"]["short_name"] == "公司一"
    assert filtered["items"][0]["content"] == "已更正"
    assert (
        cli_customers.cli_read(actor, "customer-visit.list", scoped)["items"] == filtered["items"]
    )
    candidates = cli_customers.cli_read(actor, "customer-visit.contact-options", scoped)
    assert candidates["items"] == [{"id": first["id"], "name": "候选甲"}]
    page = domain.customer_visit_ledger(actor, f.customer.pk, offset=1, limit=1)
    assert page["count"] == 2 and page["items"][0]["id"] == entry["id"]
    assert "已更正" not in str(list(BusinessOperation.objects.values("before", "after")))


def test_explicit_visit_read_deny_blocks_manage_allow(contacts):
    f = contacts
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_customer_visits")
    grant_operation(f.person, "annotation.manage_customer_visits")
    grant_operation(f.person, "annotation.view_customer_visits", effect="deny")
    assert domain.customer_contact_capabilities(f.pm)["can_manage_visits"] is False
    with pytest.raises(PermissionDenied):
        domain.create_customer_visit(
            f.pm,
            add_contact(f)["id"],
            {
                "visit_date": "2026-10-10",
                "content": "拒绝",
                "idempotency_key": "deny",
            },
        )


def test_inactive_customer_keeps_contacts_and_visits_usable(contacts):
    f = contacts
    f.customer.status = "INACTIVE"
    f.customer.save(update_fields=["status"])
    contact = add_contact(f)
    visit(f, contact["id"], "2026-10-10")
    result = domain.update_project_customer_information(
        f.actor, f.project.pk, selection(contact["id"])
    )
    assert result["customer_poc_ids"] == [contact["id"]]


def test_manual_last_visit_input_and_blank_content_rejected(contacts):
    f = contacts
    contact = add_contact(f)
    for extra in [{"last_visit_date": "2026-10-11"}, {"content": "  "}]:
        with pytest.raises(HttpError):
            domain.create_customer_visit(
                f.actor,
                contact["id"],
                {
                    "visit_date": "2026-10-10",
                    "content": "有效",
                    "idempotency_key": str(uuid4()),
                    **extra,
                },
            )
    assert models.CustomerContactVisit.objects.count() == 0


def test_patch_omitted_fields_keep_existing_roles_and_null_clears_type(contacts):
    f = contacts
    contact = add_contact(f)
    domain.update_project_customer_information(
        f.actor, f.project.pk, selection(contact["id"], customer_type="DIRECT")
    )
    result = domain.update_project_customer_information(
        f.actor, f.project.pk, {"version": 1, "customer_type": None}
    )
    assert result["customer_type"] is None
    assert result["customer_poc_ids"] == [contact["id"]]


def test_application_fields_reject_foreign_contacts_and_allow_empty_without_customer(contacts):
    f = contacts
    contact = add_contact(f, customer=f.other)
    with pytest.raises(HttpError):
        domain.validate_application_customer_fields(
            f.actor, f.customer.pk, {"customer_poc_ids": [contact["id"]]}
        )
    assert domain.validate_application_customer_fields(f.actor, None, {})["customer_poc_ids"] == []


def test_project_projection_is_batch_loaded(contacts, django_assert_num_queries):
    f = contacts
    contact = add_contact(f)
    domain.update_project_customer_information(f.actor, f.project.pk, selection(contact["id"]))
    projects = list(models.Project.objects.all())
    with django_assert_num_queries(3):
        domain.prepare_project_customer_projections(projects)
    with django_assert_num_queries(0):
        assert domain.project_customer_projection(projects[0])["customer_poc_ids"] == [
            contact["id"]
        ]


def test_options_require_real_new_application_creation_qualification(contacts):
    f = contacts
    activate_granular_permissions()
    grant_operation(f.person, "annotation.claim_requirement", "self")
    with pytest.raises(PermissionDenied):
        domain.customer_contact_options(f.pm, customer_id=f.customer.pk, company_id=f.company.pk)


def test_new_customer_permissions_require_manual_assignment():
    from modules.iam.permission_catalog import BUSINESS_CATALOG
    from modules.iam.use_cases.permission_conversion import (
        IMPLEMENTED_CONVERSION_OPERATIONS,
        MANUAL_ONLY_OPERATIONS,
    )

    expected = {
        "annotation." + name
        for name in (
            "view_customer_contacts",
            "manage_customer_contacts",
            "view_customer_visits",
            "manage_customer_visits",
            "manage_project_customers",
        )
    }
    assert expected <= MANUAL_ONLY_OPERATIONS
    assert not BUSINESS_CATALOG.keys() - IMPLEMENTED_CONVERSION_OPERATIONS - MANUAL_ONLY_OPERATIONS


def test_replay_and_unchanged_requests_audited_without_extra_business_history(contacts):
    f = contacts
    contact = add_contact(f, key="audited-create")
    add_contact(f, key="audited-create")
    domain.update_customer_contact(
        f.actor,
        contact["id"],
        {
            "version": 1,
            "name": contact["name"],
            "company_id": f.company.pk,
        },
    )
    entry = visit(f, contact["id"], "2026-10-10", key="audited-visit")
    visit(f, contact["id"], "2026-10-10", key="audited-visit")
    domain.update_customer_visit(
        f.actor,
        entry["id"],
        {
            "version": 1,
            "visit_date": "2026-10-10",
            "content": "本次沟通",
            "next_visit_ddl": "待定",
        },
    )
    domain.update_project_customer_information(f.actor, f.project.pk, selection(contact["id"]))
    domain.update_project_customer_information(
        f.actor, f.project.pk, selection(contact["id"], version=1)
    )
    assert BusinessOperation.objects.filter(action="customer_contacts.replayed").count() == 2
    assert BusinessOperation.objects.filter(action="customer_contacts.unchanged").count() == 3
    assert models.ProjectCustomerHistory.objects.count() == 1
    assert models.CustomerContactVisitHistory.objects.count() == 0


def test_failed_visit_transaction_keeps_previous_history_and_records_failure(contacts, monkeypatch):
    f = contacts
    contact = add_contact(f)
    saved = visit(f, contact["id"], "2026-10-10")

    def fail_history(*args, **kwargs):
        raise RuntimeError("simulated storage failure")

    monkeypatch.setattr(models.CustomerContactVisitHistory.objects, "create", fail_history)
    with pytest.raises(RuntimeError):
        domain.update_customer_visit(
            f.actor,
            saved["id"],
            {
                "version": 1,
                "visit_date": "2026-10-20",
                "content": "未保存内容",
            },
        )
    current = models.CustomerContactVisit.objects.get(pk=saved["id"])
    assert current.visit_date == date(2026, 10, 10)
    assert current.version == 1
    assert models.CustomerContactVisitHistory.objects.count() == 0
    assert BusinessOperation.objects.filter(action="customer_contacts.failed").exists()


def test_initializing_empty_profile_does_not_invent_change_history(contacts):
    f = contacts
    application = models.ProjectInitiationRequest.objects.create(
        actor=f.actor, snapshot={"company_id": f.company.pk}
    )
    domain.initialize_project_customer_information(f.actor, f.project, application)
    domain.initialize_project_customer_information(f.actor, f.project, application)
    assert models.ProjectCustomerProfile.objects.filter(project=f.project).count() == 1
    assert models.ProjectCustomerHistory.objects.filter(project=f.project).count() == 0


@pytest.mark.django_db(transaction=True)
def test_concurrent_replay_creates_one_contact_and_stale_project_edit_loses(contacts):
    from concurrent.futures import ThreadPoolExecutor

    from django.db import close_old_connections

    f = contacts

    def create_once():
        close_old_connections()
        try:
            return add_contact(f, key="concurrent-create")["id"]
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        ids = list(executor.map(lambda _: create_once(), range(2)))
    assert ids[0] == ids[1]
    assert models.CustomerContact.objects.count() == 1

    def update_once(customer_type):
        close_old_connections()
        try:
            domain.update_project_customer_information(
                f.actor, f.project.pk, selection(ids[0], customer_type=customer_type)
            )
            return "saved"
        except HttpError as error:
            assert error.status_code == 409
            return "conflict"
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(update_once, ["DIRECT", "RESELL"]))
    assert sorted(outcomes) == ["conflict", "saved"]
    assert models.ProjectCustomerProfile.objects.get(project=f.project).version == 1
    assert models.ProjectCustomerHistory.objects.filter(project=f.project).count() == 1


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
@pytest.mark.parametrize(
    "operation",
    [
        "view_customer_contacts",
        "manage_customer_contacts",
        "view_customer_visits",
        "manage_customer_visits",
        "manage_project_customers",
    ],
)
def test_customer_domain_authority_opens_only_basic_customer_directory(contacts, mode, operation):
    from modules.annotation.use_cases.catalog import customer_detail, customer_summary
    from modules.iam.models import BusinessPermissionCutover

    f = contacts
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": mode})
    grant_operation(f.person, "annotation." + operation)
    f.customer.taxpayer_id = "restricted-tax-id"
    f.customer.save(update_fields=["taxpayer_id"])
    page = customer_summary(f.pm)
    assert page["count"] == 2
    assert {item["customer_id"] for item in page["items"]} == {f.customer.pk, f.other.pk}
    assert all(
        set(item) == {"customer_id", "customer_code", "customer_name", "customer_full_name"}
        for item in page["items"]
    )
    with pytest.raises(PermissionDenied):
        customer_detail(f.pm, f.customer.pk)
    contact = add_contact(f)
    if operation != "view_customer_contacts":
        with pytest.raises(Http404):
            domain.customer_contact_detail(f.pm, contact["id"])
    if operation != "view_customer_visits":
        with pytest.raises(PermissionDenied):
            domain.customer_visit_summary(f.pm, contact["id"])
    grant_operation(f.person, "annotation." + operation, effect="deny")
    with pytest.raises(PermissionDenied):
        customer_summary(f.pm)
