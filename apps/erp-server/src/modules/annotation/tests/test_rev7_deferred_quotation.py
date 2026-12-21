from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied

from modules.annotation import services
from modules.annotation.models import Project, ProjectInitiationRequest, SubprojectApprovalEvent

from . import test_rev7_subprojects as foundation

subproject_fixture = foundation.subproject_fixture
review_fixture = foundation.review_fixture
rev7 = foundation.rev7

pytestmark = pytest.mark.django_db


def quote_manager(f):
    from tests.granular_helpers import grant_operation

    # Rev7 quoting is a separately delegated responsibility, not implied by
    # initiating the child project or holding quotation write scope.
    grant_operation(f.person, "annotation.perform_project_quotation")


def test_deferred_child_quote_keeps_original_no_price_approval(rev7):
    f = rev7
    quote_manager(f)
    draft = f.save(project_name="待报价子项目", quotation=None)
    approved = services.direct_initiate_subproject_application(
        f.creator, draft["id"], foundation.command(draft)
    )
    project = Project.objects.get(pk=approved["project_id"])
    original = SubprojectApprovalEvent.objects.get(application_id=draft["id"])
    snapshot = original.snapshot.copy()
    assert original.quote_id is None
    listed = services.quotations(f.creator, stage="WAITING_QUOTE")
    assert project.pk in [row["project_id"] for row in listed["items"]]
    quote = services.quotation_create(
        f.creator,
        {
            "project_id": project.pk,
            "idempotency_key": str(uuid4()),
            "submit": False,
        },
    )
    assert quote["status"] == "DRAFT"
    assert quote["source_application_id"] == draft["id"]
    quote = services.quotation_update(
        f.creator,
        quote["quote_id"],
        {
            "version": quote["version"],
            "pricing_method": "计件",
            "unit_price": "3.125000",
        },
    )
    result = services.quotation_submit(
        f.creator,
        quote["quote_id"],
        {
            "version": quote["version"],
            "idempotency_key": str(uuid4()),
        },
    )
    assert result["status"] == "SUCCEEDED"
    project.refresh_from_db()
    assert project.status == "WAITING_START"
    original.refresh_from_db()
    assert original.quote_id is None and original.snapshot == snapshot
    assert (
        ProjectInitiationRequest.objects.get(pk=draft["id"]).details.get("confirmed_quote_id")
        is None
    )


def test_quote_manager_with_scoped_quote_deny_cannot_create(rev7):
    from tests.granular_helpers import grant_operation

    f = rev7
    quote_manager(f)
    draft = f.save(project_name="拒绝报价子项目", quotation=None)
    approved = services.direct_initiate_subproject_application(
        f.creator, draft["id"], foundation.command(draft)
    )
    grant_operation(f.person, "annotation.change_quotation", "all", effect="deny")
    with pytest.raises(PermissionDenied):
        services.quotation_create(
            f.creator,
            {
                "project_id": approved["project_id"],
                "idempotency_key": str(uuid4()),
                "submit": True,
                "pricing_method": "计件",
                "unit_price": "1",
            },
        )


def test_cutover_infers_only_evidenced_paths_and_never_replays_creation(rev7):
    from modules.approval.models import ApprovalTask
    from modules.audit.models import BusinessOperation

    draft = rev7.save(project_name="存量快捷子项目", quotation=None)
    result = services.direct_initiate_subproject_application(
        rev7.creator, draft["id"], foundation.command(draft)
    )
    pk = result["project_id"]
    original = Project.objects.get(pk=pk)
    counts = (
        ApprovalTask.objects.count(),
        BusinessOperation.objects.count(),
        SubprojectApprovalEvent.objects.count(),
    )
    preview = services.reconcile_initiation_paths()
    assert any(r["project_id"] == pk and r["requires_trial"] is False for r in preview["eligible"])
    assert Project.objects.get(pk=pk).requires_trial is None
    assert pk in services.reconcile_initiation_paths(apply=True)["updated"]
    assert services.reconcile_initiation_paths(apply=True)["updated"] == []
    row = Project.objects.get(pk=pk)
    assert not row.requires_trial and row.quotation_timing == "BEFORE_START"
    assert (row.version, row.status) == (original.version, original.status)
    assert counts == (
        ApprovalTask.objects.count(),
        BusinessOperation.objects.count(),
        SubprojectApprovalEvent.objects.count(),
    )
