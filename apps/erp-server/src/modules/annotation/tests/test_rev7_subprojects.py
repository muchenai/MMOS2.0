from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from modules.annotation import services
from modules.annotation.models import Project, ProjectInitiationRequest, ProjectQuote, ProjectTrial
from modules.annotation.models.project_flow import ProjectFlowEvent
from modules.approval.models import ApprovalTask
from modules.iam.models import PermissionScope

from . import test_subproject_reviews as foundation_tests

review_fixture = foundation_tests.review_fixture
subproject_fixture = foundation_tests.subproject_fixture

pytestmark = pytest.mark.django_db


@pytest.fixture
def rev7(review_fixture, settings):
    settings.PROJECT_FLOW_REVISION = 7
    return review_fixture


def command(row):
    return dict(version=row["version"], idempotency_key=str(uuid4()))


def pm_only(f):
    f.parent.pm = f.person
    f.parent.save(update_fields=["pm"])
    PermissionScope.objects.filter(
        person=f.person, permission__codename__in=["direct_create_project", "assign_application_pm"]
    ).delete()
    f.creator.user_permissions.clear()
    from django.contrib.auth.models import Permission

    f.creator.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_project")
    )
    for name in ("_perm_cache", "_user_perm_cache", "_group_perm_cache"):
        f.creator.__dict__.pop(name, None)


@pytest.mark.parametrize("deny_own", [False, True])
def test_saved_pm_draft_preserves_entry_after_promotion(rev7, deny_own):
    from django.contrib.auth.models import Permission
    from tests.granular_helpers import grant_operation

    f = rev7
    pm_only(f)
    draft = f.save(project_name="PM draft", quotation=None)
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
    if f.mode == "LEGACY":
        grant_operation(f.person, "annotation.view_project", "all")
    if deny_own:
        f.grant.scope = "all"
        f.grant.save()
        grant_operation(f.person, "annotation.create_subproject", "self", effect="deny")
        assert not services.application_detail(f.creator, draft["id"])["can_submit"]
        with pytest.raises(PermissionDenied):
            f.submit(draft)
        with pytest.raises(PermissionDenied):
            f.save(
                application_id=draft["id"],
                version=draft["version"],
                idempotency_key="denied-edit",
                project_name="Denied change",
                quotation=None,
            )
        return
    detail = services.application_detail(f.creator, draft["id"])
    assert detail["can_submit"] and not detail["can_assign_pm"]
    saved = f.save(
        application_id=draft["id"],
        version=draft["version"],
        idempotency_key="after-promotion",
        project_name="PM draft changed",
        quotation=None,
    )
    assert saved["initiation_entry"] == "PM"
    assert f.submit(saved)["status"] == "SUBMITTED"


def test_rev7_pm_child_requires_separate_review_without_quote(rev7):
    f = rev7
    pm_only(f)
    draft = f.save(project_name="PM child", quotation=None)
    assert draft["flow_revision"] == 7
    assert draft["can_submit"] and not draft["can_direct_initiate"]
    submitted = f.submit(draft)
    assert submitted["status"] == "SUBMITTED"
    task = ApprovalTask.objects.get(pk=submitted["todo_id"])
    assert not task.quotation_policy_version_id
    assert not task.details.get("snapshot", {}).get("quotation_composite")
    with pytest.raises(PermissionDenied):
        f.approve(submitted, actor=f.creator)
    approved = f.approve(submitted)
    project = Project.objects.get(pk=approved["project_id"])
    assert (project.status, project.flow_revision, project.pm_id) == (
        "WAITING_QUOTE",
        7,
        f.person.pk,
    )
    assert not ProjectQuote.objects.filter(project=project).exists()
    assert not ProjectTrial.objects.filter(project=project).exists()
    assert approved["confirmed_quote_id"] is None


def test_rev7_pmo_optional_quote_direct_and_idempotent(rev7):
    f = rev7
    draft = f.save(project_name="PMO child", quotation=None)
    assert draft["can_direct_initiate"] and not draft["can_submit"]
    payload = command(draft)
    approved = services.direct_initiate_subproject_application(f.creator, draft["id"], payload)
    replay = services.direct_initiate_subproject_application(f.creator, draft["id"], payload)
    assert replay["project_id"] == approved["project_id"]
    project = Project.objects.get(pk=approved["project_id"])
    assert project.status == "WAITING_QUOTE"
    assert not ProjectQuote.objects.filter(project=project).exists()
    assert not ApprovalTask.objects.filter(instance__object_id=str(draft["id"])).exists()


def test_rev7_valid_child_quote_waits_start(rev7):
    f = rev7
    draft = f.draft()
    approved = services.direct_initiate_subproject_application(
        f.creator, draft["id"], command(draft)
    )
    project = Project.objects.get(pk=approved["project_id"])
    assert (project.status, project.flow_revision) == ("WAITING_START", 7)
    quote = ProjectQuote.objects.get(project=project)
    assert quote.status == "SUCCEEDED"
    assert str(quote.unit_price) == "2.125000"
    assert not ProjectTrial.objects.filter(project=project).exists()
    assert ProjectFlowEvent.objects.filter(source_key=f"startup:{project.pk}").exists()


@pytest.mark.parametrize(
    "quotation",
    [
        {},
        {"pricing_method": "计件"},
        {"unit_price": "2"},
        {"pricing_method": "计件", "unit_price": "0"},
    ],
)
def test_rev7_invalid_quote_never_becomes_missing(rev7, quotation):
    f = rev7
    draft = f.save(project_name="Bad quote", quotation=quotation)
    with pytest.raises(HttpError) as error:
        services.direct_initiate_subproject_application(f.creator, draft["id"], command(draft))
    assert error.value.status_code == 422
    assert ProjectInitiationRequest.objects.get(pk=draft["id"]).project_id is None


def test_rev7_pmo_requires_pm_and_pm_cannot_assign(rev7):
    f = rev7
    with pytest.raises(HttpError):
        f.save(project_name="No PM", pm_id=None)
    pm_only(f)
    with pytest.raises(PermissionDenied):
        f.save(project_name="Forged PM", pm_id=f.other_person.pk)


def test_rev7_pm_cannot_smuggle_final_quote(rev7):
    f = rev7
    pm_only(f)
    with pytest.raises(PermissionDenied):
        f.save(
            project_name="PM priced child", quotation={"pricing_method": "计件", "unit_price": "2"}
        )
    assert not ProjectInitiationRequest.objects.exists()


def test_rev7_quote_read_remains_independent_from_application_read(rev7):
    f = rev7
    draft = f.draft()
    from tests.granular_helpers import grant_operation

    grant_operation(f.person, "annotation.view_quotation", "all", effect="deny")
    detail = services.application_detail(f.creator, draft["id"])
    assert detail["can_view_quotation"] is False
    assert detail["quotation"] is None


def test_rev7_pm_creation_permission_requires_own_scope(rev7):
    f = rev7
    pm_only(f)
    from tests.granular_helpers import grant_operation

    f.grant.scope = "all"
    f.grant.save()
    grant_operation(f.person, "annotation.create_subproject", "self", effect="deny")
    assert not services.capabilities(f.creator)["operations"]["annotation.create_subproject"]
    with pytest.raises(PermissionDenied):
        f.save(project_name="No own creation")
    assert not ProjectInitiationRequest.objects.exists()


def test_saved_revision1_child_keeps_policy_and_operating_behavior(rev7, settings):
    f = rev7
    settings.PROJECT_FLOW_REVISION = 1
    draft = f.draft()
    settings.PROJECT_FLOW_REVISION = 7
    submitted = f.submit(draft)
    assert submitted["flow_revision"] == 1
    assert submitted["status"] == "SUBMITTED"
    frozen = ProjectInitiationRequest.objects.get(pk=submitted["id"])
    assert frozen.details["quotation_composite"] is True
    assert frozen.details["quotation_policy"]
    approved = f.approve(submitted)
    project = Project.objects.get(pk=approved["project_id"])
    assert (project.flow_revision, project.status) == (1, "OPERATING")
    assert (
        str(ProjectQuote.objects.get(project=project).unit_price) == frozen.quotation["unit_price"]
    )


def test_rev7_unquoted_pmo_creation_does_not_require_quote_authority(rev7):
    from tests.granular_helpers import grant_operation

    f = rev7
    for code in ("view_quotation", "change_quotation"):
        grant_operation(f.person, "annotation." + code, "all", effect="deny")
    draft = f.save(project_name="Only initiation", quotation=None)
    assert draft["can_direct_initiate"]
    approved = services.direct_initiate_subproject_application(
        f.creator, draft["id"], command(draft)
    )
    assert Project.objects.get(pk=approved["project_id"]).status == "WAITING_QUOTE"
    assert not ProjectQuote.objects.exists()


def test_rev7_child_signing_customer_confirms_initial_price_and_waits_for_links(rev7):
    f = rev7
    f.parent.customer.requires_quotation_signing = True
    f.parent.customer.save(update_fields=["requires_quotation_signing"])
    draft = f.draft()
    approved = services.direct_initiate_subproject_application(
        f.creator, draft["id"], command(draft)
    )
    project = Project.objects.get(pk=approved["project_id"])
    quote = ProjectQuote.objects.get(project=project)
    assert project.status == "WAITING_START"
    assert quote.status == "SUCCEEDED"
    assert quote.unit_price > 0
    assert quote.submitted_at is not None
    assert approved["confirmed_quote_id"] == quote.pk
    assert project.signing.required is True
    assert project.signing.state == "PENDING"
    assert quote.signing_required_at_review is None
    assert ProjectFlowEvent.objects.filter(source_key=f"startup:{project.pk}").exists()
