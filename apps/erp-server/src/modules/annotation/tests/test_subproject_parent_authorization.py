from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation

from modules.annotation import services
from modules.annotation.models import Project, ProjectInitiationRequest, SubprojectCommand
from modules.annotation.subproject_queries import inheritance
from modules.approval.models import ApprovalTask
from modules.audit.models import BusinessOperation

from . import test_rev7_subprojects as foundation_tests

rev7 = foundation_tests.rev7
review_fixture = foundation_tests.review_fixture
subproject_fixture = foundation_tests.subproject_fixture

pytestmark = pytest.mark.django_db


@pytest.fixture
def pm_parent(rev7):
    f = rev7
    foreign = Project.objects.create(
        project_code="FOREIGN-PARENT",
        project_name="Other PM parent",
        customer=f.customer,
        pm=f.other_person,
        status="OPERATING",
    )
    # Capture a previously available token before restricting the actor to PM.
    f.foreign_preview = services.subproject_inheritance(f.creator, foreign.pk)
    f.foreign = foreign
    foundation_tests.pm_only(f)
    return f


def draft_payload(parent, preview, **extra):
    return {
        "parent_id": parent.pk,
        "parent_version": preview["parent_version"],
        "inheritance_token": preview["inheritance_token"],
        "idempotency_key": "parent-authorization-draft",
        "project_name": "Authorized child",
        **extra,
    }


def test_pm_parent_options_filter_before_count_search_and_pagination(pm_parent):
    f = pm_parent
    page = services.subproject_parent_options(f.creator, {"limit": 1})
    assert page["count"] == 1
    assert [row["id"] for row in page["items"]] == [f.parent.pk]
    assert services.subproject_parent_options(f.creator, {"search": "FOREIGN"}) == {
        "count": 0,
        "items": [],
    }


@pytest.mark.parametrize("owner", ["other", "unassigned"])
def test_pm_cannot_preview_arbitrary_foreign_parent_id(pm_parent, owner):
    f = pm_parent
    if owner == "unassigned":
        Project.objects.filter(pk=f.foreign.pk).update(pm=None)
    with pytest.raises(PermissionDenied):
        services.subproject_inheritance(f.creator, f.foreign.pk)


@pytest.mark.parametrize("entry", ["CREATE", "PROJECT_DETAIL"])
def test_pm_cannot_save_foreign_parent_with_previously_obtained_token(pm_parent, entry):
    f = pm_parent
    payload = draft_payload(
        f.foreign,
        f.foreign_preview,
        entry_source=entry,
        entry_parent_id=f.foreign.pk if entry == "PROJECT_DETAIL" else None,
    )
    with pytest.raises(PermissionDenied):
        services.save_subproject_application(f.creator, payload)
    assert not ProjectInitiationRequest.objects.exists()
    assert not BusinessOperation.objects.filter(action="subproject.draft_saved").exists()


@pytest.mark.parametrize("promoted", [False, True])
def test_saved_pm_entry_rechecks_parent_before_save_replay(pm_parent, promoted):
    f = pm_parent
    payload = draft_payload(f.parent, f.preview())
    draft = services.save_subproject_application(f.creator, payload)
    if promoted:
        from django.contrib.auth.models import Permission

        for code in (
            "assign_application_pm",
            "direct_create_project",
            "view_application",
            "edit_application",
        ):
            grant_operation(f.person, "annotation." + code)
            f.creator.user_permissions.add(
                Permission.objects.get(content_type__app_label="annotation", codename=code)
            )
        grant_operation(f.person, "annotation.view_project", "all")
    Project.objects.filter(pk=f.parent.pk).update(pm=f.other_person)
    before = ProjectInitiationRequest.objects.filter(pk=draft["id"]).values().get()
    with pytest.raises(PermissionDenied):
        services.save_subproject_application(f.creator, payload)
    assert ProjectInitiationRequest.objects.filter(pk=draft["id"]).values().get() == before


def test_old_save_replay_checks_current_parent_and_fresh_command_can_repair_it(pm_parent):
    f = pm_parent
    original_payload = draft_payload(f.parent, f.preview())
    first = services.save_subproject_application(f.creator, original_payload)
    f.foreign.pm = f.person
    f.foreign.save(update_fields=["pm"])
    second = f.save(
        project=f.foreign,
        application_id=first["id"],
        version=first["version"],
        idempotency_key="change-to-second-parent",
        quotation=None,
    )
    Project.objects.filter(pk=f.foreign.pk).update(pm=f.other_person)
    before = ProjectInitiationRequest.objects.filter(pk=first["id"]).values().get()
    with pytest.raises(PermissionDenied):
        services.save_subproject_application(f.creator, original_payload)
    assert ProjectInitiationRequest.objects.filter(pk=first["id"]).values().get() == before
    repaired = f.save(
        application_id=first["id"],
        version=second["version"],
        idempotency_key="restore-owned-parent",
        quotation=None,
    )
    assert repaired["parent_id"] == f.parent.pk
    assert repaired["can_edit"] is True


@pytest.mark.parametrize("replay", [False, True])
def test_pm_submit_rechecks_parent_ownership_including_replay(pm_parent, replay):
    f = pm_parent
    draft = f.save(project_name="PM authorized child", quotation=None)
    payload = {"version": draft["version"], "idempotency_key": str(uuid4())}
    if replay:
        services.submit_subproject_application(f.creator, draft["id"], payload)
    Project.objects.filter(pk=f.parent.pk).update(pm=f.other_person)
    if not replay:
        # Model a pre-fix foreign-parent draft with an otherwise fresh snapshot.
        f.parent.refresh_from_db()
        preview = inheritance(f.parent)
        ProjectInitiationRequest.objects.filter(pk=draft["id"]).update(
            inheritance_snapshot=preview, parent_version=preview["parent_version"]
        )
    before = ProjectInitiationRequest.objects.filter(pk=draft["id"]).values().get()
    before_tasks = list(ApprovalTask.objects.values())
    before_commands = list(SubprojectCommand.objects.values())
    with pytest.raises(PermissionDenied):
        services.submit_subproject_application(f.creator, draft["id"], payload)
    assert ProjectInitiationRequest.objects.filter(pk=draft["id"]).values().get() == before
    assert list(ApprovalTask.objects.values()) == before_tasks
    assert list(SubprojectCommand.objects.values()) == before_commands


def test_pm_submission_cannot_be_approved_after_parent_reassignment(pm_parent):
    f = pm_parent
    submitted = f.submit(f.save(project_name="PM pending child", quotation=None))
    Project.objects.filter(pk=f.parent.pk).update(pm=f.other_person)
    with pytest.raises(HttpError) as error:
        f.approve(submitted)
    assert error.value.status_code == 409
    assert ApprovalTask.objects.get(pk=submitted["todo_id"]).status == "PENDING"
    assert not Project.objects.filter(project_type="SUBPROJECT").exists()


def test_pm_draft_capabilities_drop_after_parent_reassignment_but_withdraw_remains(pm_parent):
    f = pm_parent
    draft = f.save(project_name="PM owned child", quotation=None)
    assert draft["can_edit"] and draft["can_submit"]
    Project.objects.filter(pk=f.parent.pk).update(pm=f.other_person)
    detail = services.application_detail(f.creator, draft["id"])
    assert detail["can_edit"] is False
    assert detail["can_submit"] is False
    assert detail["can_withdraw"] is True


@pytest.mark.parametrize("invalid", ["no_grant", "inactive"])
def test_parent_access_still_requires_current_creator_eligibility(pm_parent, invalid):
    f = pm_parent
    preview = f.preview()
    if invalid == "no_grant":
        f.grant.delete()
    else:
        f.creator.is_active = False
        f.creator.save(update_fields=["is_active"])
    for operation in (
        lambda: services.subproject_parent_options(f.creator, {}),
        lambda: services.subproject_inheritance(f.creator, f.parent.pk),
        lambda: services.save_subproject_application(f.creator, draft_payload(f.parent, preview)),
    ):
        with pytest.raises(PermissionDenied):
            operation()
    assert not ProjectInitiationRequest.objects.exists()


def test_pmo_retains_existing_foreign_parent_projection_and_creation_authority(rev7):
    f = rev7
    assert f.parent.pm_id != f.person.pk
    assert f.parent.pk in {
        row["id"] for row in services.subproject_parent_options(f.creator, {})["items"]
    }
    assert f.preview()["parent_id"] == f.parent.pk
    draft = f.save(project_name="PMO foreign parent child", quotation=None)
    result = services.direct_initiate_subproject_application(
        f.creator,
        draft["id"],
        {"version": draft["version"], "idempotency_key": str(uuid4())},
    )
    assert Project.objects.get(pk=result["project_id"]).parent_id == f.parent.pk


def test_pmo_submit_replay_requires_current_pmo_authority(rev7):
    f = rev7
    draft = f.save(project_name="PMO submitted child", quotation=None)
    payload = {"version": draft["version"], "idempotency_key": str(uuid4())}
    first = services.submit_subproject_application(f.creator, draft["id"], payload)
    assert first["status"] == "APPROVED"
    foundation_tests.pm_only(f)
    with pytest.raises(PermissionDenied):
        services.submit_subproject_application(f.creator, draft["id"], payload)
    assert Project.objects.filter(project_type="SUBPROJECT").count() == 1


@pytest.mark.parametrize("change", ["version", "field"])
def test_owned_parent_still_requires_fresh_inheritance_token(pm_parent, change):
    f = pm_parent
    payload = draft_payload(f.parent, f.preview())
    updates = {"version": 2} if change == "version" else {"remarks": "Changed"}
    Project.objects.filter(pk=f.parent.pk).update(**updates)
    with pytest.raises(HttpError) as error:
        services.save_subproject_application(f.creator, payload)
    assert error.value.status_code == 409
    assert not ProjectInitiationRequest.objects.exists()
