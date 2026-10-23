"""Profit uploads follow real quotation scope, not broad project editing."""

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils import timezone
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)
from tests.test_controlled_files import PNG
from tests.test_permission_conversion import apply, preview

from modules.annotation import services as annotation
from modules.annotation.models import (
    Customer,
    Project,
    ProjectQuote,
    ProjectRequirement,
    ProjectTrial,
    ProjectTrialResultRevision,
)
from modules.iam import services as iam
from modules.iam.models import User
from modules.integration import services as files

pytestmark = pytest.mark.django_db


@pytest.fixture(params=["LEGACY", "GRANULAR"])
def profit_actor(settings, tmp_path, request):
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    actor, person = create_ready_actor(settings, suffix="profit-writer")
    iam.initialize_project_roles()
    actor.groups.add(Group.objects.get(name="ERP Project PM"))
    if request.param == "GRANULAR":
        activate_granular_permissions()
        for code in ("view_project", "edit_project_basics", "view_quotation"):
            grant_operation(person, "annotation." + code, "self")
    customer = Customer.objects.create(customer_name="合成利润附件客户")
    requirement = ProjectRequirement.objects.create(
        customer=customer, name="利润附件需求", is_legacy=False
    )
    project = Project.objects.create(
        customer=customer,
        requirement=requirement,
        pm=person,
        project_code="PROFIT-SCOPE",
        project_name="利润附件项目",
        status="OPERATING",
        is_legacy=False,
    )
    return actor, person, project


def test_default_pm_cannot_upload_profit_but_keeps_project_and_evidence(profit_actor):
    from django.core.files.uploadedfile import SimpleUploadedFile

    actor, _person, project = profit_actor
    edit = "edit_project_basics" if iam.business_permissions_enabled() else "change_project"
    assert iam.project_has_permission(actor, "annotation." + edit, owner_person_id=project.pm_id)
    assert iam.project_has_permission(
        actor, "annotation.view_quotation", owner_person_id=project.pm_id
    )
    assert not iam.project_has_permission(
        actor, "annotation.change_quotation", owner_person_id=project.pm_id
    )
    assert annotation.project_detail(actor, project.pk)["project_id"] == project.pk
    if iam.business_permissions_enabled():
        grant_operation(_person, "annotation.create_acceptance", "self")
    files.upload_file(actor, project.pk, "EVIDENCE", SimpleUploadedFile("proof.png", PNG))
    with pytest.raises(PermissionDenied):
        files.upload_file(actor, project.pk, "PROFIT", SimpleUploadedFile("profit.png", PNG))


def test_explicit_quote_write_requires_live_read_write_and_owner_scope(profit_actor, settings):
    actor, person, project = profit_actor
    grant_operation(person, "annotation.change_quotation", "self")
    annotation.project_file_access(actor, project.pk, purpose="PROFIT", write=True)
    for code in ("view_quotation", "change_quotation"):
        deny = grant_operation(person, "annotation." + code, "self", effect="deny")
        with pytest.raises(PermissionDenied):
            annotation.project_file_access(actor, project.pk, purpose="PROFIT", write=True)
        deny.delete()
    _other, other = create_ready_actor(settings, suffix="profit-other")
    project.pm = other
    project.save(update_fields=["pm"])
    with pytest.raises((PermissionDenied, Http404)):
        annotation.project_file_access(actor, project.pk, purpose="PROFIT", write=True)


def test_successful_quote_amendment_authority_retains_profit_upload(profit_actor):
    actor, person, project = profit_actor
    grant_operation(person, "annotation.request_quotation_amendment", "self")
    trial = ProjectTrial.objects.create(project=project, status="SUCCEEDED", result="SUCCESS")
    revision = ProjectTrialResultRevision.objects.create(
        trial=trial, revision=1, result="SUCCESS", recorded_by=actor, recorded_at=timezone.now()
    )
    ProjectQuote.objects.create(
        project=project,
        status="SUCCEEDED",
        round=1,
        created_by=actor,
        is_legacy=False,
        trial_result_revision=revision,
        submitted_by=actor,
        submitted_at=timezone.now(),
        pricing_method="计件",
        unit_price="1.00",
    )
    annotation.project_file_access(actor, project.pk, purpose="PROFIT", write=True)
    project.status = "CLOSED"
    project.save(update_fields=["status"])
    with pytest.raises(PermissionDenied):
        annotation.project_file_access(actor, project.pk, purpose="PROFIT", write=True)


def test_new_pm_template_conversion_does_not_manufacture_quote_or_profit_write(settings):
    actor, _person = create_ready_actor(settings, suffix="profit-conversion")
    iam.initialize_project_roles()
    actor.groups.add(Group.objects.get(name="ERP Project PM"))
    admin = User.objects.create(username="profit-conversion-admin", is_superuser=True)
    report = preview(admin)
    assert report["blocked_reasons"] == []
    row = next(item for item in report["comparisons"] if item["user_id"] == actor.pk)
    for side in ("before", "after"):
        assert row[side]["annotation.change_quotation"] == "none"
        assert row[side]["files.PROFIT.write"] == "none"
    apply(admin, report)
    assert not iam.business_has_permission(actor, "annotation.change_quotation")
    assert not Permission.objects.filter(user=actor, codename="change_quotation").exists()
