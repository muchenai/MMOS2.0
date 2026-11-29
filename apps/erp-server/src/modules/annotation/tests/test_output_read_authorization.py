"""Output content reads never inherit a synchronization-only grant."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja import NinjaAPI
from ninja.testing import TestClient
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)

from modules.annotation import services
from modules.annotation.models import (
    Customer,
    Project,
    ProjectOutputConfiguration,
    ProjectOutputError,
    ProjectOutputFact,
    ProjectOutputSyncJob,
)
from modules.annotation.output_api import router
from modules.iam.models import BusinessPermissionCutover, User

VIEW = "annotation.view_project_output"
SYNC = "annotation.sync_project_output"


def output_client():
    from erp_server.api import permission_denied

    api = NinjaAPI(urls_namespace=f"output-read-{uuid4()}")
    api.add_exception_handler(PermissionDenied, permission_denied)
    api.add_router("", router)
    return TestClient(api)


@pytest.fixture(params=["LEGACY", "GRANULAR"])
def output_access_fixture(request, db, settings):
    mode = request.param
    actor, person = create_ready_actor(settings, suffix="output-read")
    attach_company_fixture(person)
    if mode == "GRANULAR":
        activate_granular_permissions()
    else:
        BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": mode})

    def grant(code, scope="all", *, effect="allow"):
        return grant_operation(person, code, scope, effect=effect)

    customer = Customer.objects.create(customer_name="Output read customer")
    today = timezone.localdate()

    def project(code, *, own=True):
        # Projects now default to TRIAL (dd9adb77), whose non-trial output facts are
        # hidden from output reads; keep the pre-change non-trial status.
        row = Project.objects.create(
            project_code=code,
            project_name=code,
            customer=customer,
            pm=person if own else None,
            status="OPERATING",
        )
        ProjectOutputConfiguration.objects.create(
            project=row,
            updated_by=actor,
            source_status="CONFIGURED",
            validated_at=timezone.now(),
            logical_source_id="read-source",
        )
        job = ProjectOutputSyncJob.objects.create(
            project=row,
            actor=actor,
            date_from=today,
            date_to=today,
            source_version=1,
            logical_source_id="read-source",
            status="SUCCEEDED",
            authority_mode="APPROVAL",
            error_count=1,
        )
        ProjectOutputFact.objects.create(
            project=row,
            last_job=job,
            logical_source_id="read-source",
            source_record_key="read-row",
            business_key="a" * 64,
            source_version=1,
            person=person,
            person_key="b" * 64,
            employee_no=person.employee_no,
            person_name=person.name,
            work_date=today,
            output_quantity=123,
            normalized_fields={"产出量": "123", "试标成本": "456"},
        )
        ProjectOutputError.objects.create(
            job=job, row_index=1, code="invalid_number", raw_fields={"试标成本": "secret-cost"}
        )
        return row, job

    own, job = project("READ-OWN")
    other, other_job = project("READ-OTHER", own=False)
    return SimpleNamespace(
        actor=actor,
        person=person,
        mode=mode,
        grant=grant,
        own=own,
        job=job,
        other=other,
        other_job=other_job,
        today=today,
    )


def content_paths(project_id, job_id):
    return [
        f"/projects/{project_id}/output-records",
        f"/projects/{project_id}/output-people/{'b' * 64}/records",
        f"/projects/{project_id}/output-summary",
        f"/output-jobs/{job_id}",
        f"/projects/{project_id}/output-jobs",
        f"/output-projects/{project_id}",
    ]


def test_sync_only_cannot_read_content_or_errors(output_access_fixture):
    f = output_access_fixture
    # Match the original probe's direct legacy grant as well as granular grants.
    if f.mode == "LEGACY":
        f.actor.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="annotation", codename="sync_project_output"
            )
        )
    else:
        f.grant(SYNC)
    client = output_client()
    for path in content_paths(f.own.pk, f.job.pk):
        assert client.get(path, auth=f.actor).status_code == 403, path
    assert client.get("/output-projects", auth=f.actor).status_code == 403
    item = services.output_workspace(f.actor, {"project_id": f.own.pk})["items"][0]
    assert item["can_sync_permission"] is True
    assert item["can_view_output"] is False
    assert item["summary"] is None and item["latest_job"] is None
    submitted = client.post(
        f"/projects/{f.own.pk}/output-sync-requests",
        auth=f.actor,
        json={
            "version": 1,
            "date_from": f.today.isoformat(),
            "date_to": f.today.isoformat(),
            "idempotency_key": str(uuid4()),
        },
    )
    assert submitted.status_code == 200 and submitted.json()["status"] == "QUEUED"
    assert services.output_backfill_request_detail(f.actor, f.job.pk)["id"] == f.job.pk
    receipt = services.output_backfill_request_detail(f.actor, f.job.pk)
    assert "raw_fields" not in str(receipt) and "secret-cost" not in str(receipt)
    stranger = User.objects.create_user(username="output-other-initiator")
    f.job.actor = stranger
    f.job.save(update_fields=["actor"])
    with pytest.raises(PermissionDenied):
        services.output_backfill_request_detail(f.actor, f.job.pk)


def test_personnel_history_applies_project_and_output_scopes(output_access_fixture):
    from django.http import Http404

    from modules.hr.models import Person

    f = output_access_fixture
    f.grant("annotation.view_project", "self")
    f.grant(VIEW, "self")
    other_pm = Person.objects.create(employee_no="OTHER-PM", name="Other PM")
    for project, pm in [(f.own, f.person), (f.other, other_pm)]:
        Project.objects.filter(pk=project.pk).update(
            is_legacy=False, project_origin="HISTORICAL_IMPORT", pm=pm
        )
    key = f"person:{f.person.pk}"
    args = {"output_project_id": None, "offset": 0, "limit": 20}
    page = services.project_personnel_output_history(f.actor, f.own.pk, key, **args)
    assert [entry["id"] for entry in page["projects"]] == [f.own.pk]
    assert [(row["project_id"], row["normalized_fields"]["产出量"]) for row in page["items"]] == [
        (f.own.pk, "123")
    ]
    with pytest.raises(PermissionDenied):
        services.project_personnel_output_history(
            f.actor, f.own.pk, key, **{**args, "output_project_id": f.other.pk}
        )
    with pytest.raises(Http404):
        services.project_personnel_output_history(f.actor, f.own.pk, "person:0", **args)


@pytest.mark.parametrize("with_sync", [False, True])
def test_view_reads_content_and_sync_remains_independent(output_access_fixture, with_sync):
    f = output_access_fixture
    f.grant(VIEW)
    if with_sync:
        f.grant(SYNC)
    client = output_client()
    for path in content_paths(f.own.pk, f.job.pk):
        assert client.get(path, auth=f.actor).status_code == 200, path
    assert client.get(f"/output-jobs/{f.job.pk}", auth=f.actor).json()["errors"][0][
        "raw_fields"
    ] == {"试标成本": "secret-cost"}
    response = client.post(
        f"/projects/{f.own.pk}/output-sync-requests",
        auth=f.actor,
        json={
            "version": 1,
            "date_from": f.today.isoformat(),
            "date_to": f.today.isoformat(),
            "idempotency_key": str(uuid4()),
        },
    )
    assert response.status_code == (200 if with_sync else 403)
    if with_sync:
        assert response.json()["status"] == "QUEUED"


def test_self_scope_does_not_inherit_broader_sync_scope(output_access_fixture):
    f = output_access_fixture
    f.grant(VIEW, "self")
    f.grant(SYNC)
    client = output_client()
    assert client.get(f"/projects/{f.own.pk}/output-records", auth=f.actor).status_code == 200
    for path in content_paths(f.other.pk, f.other_job.pk):
        assert client.get(path, auth=f.actor).status_code == 403, path
    assert services.output_projects(f.actor, {})["count"] == 1
    workspace = {r["project_id"]: r for r in services.output_workspace(f.actor, {})["items"]}
    assert workspace[f.other.pk]["can_sync_permission"] is True
    assert workspace[f.other.pk]["summary"] is None


@pytest.mark.parametrize("deny_scope", ["self", "all"])
def test_view_deny_is_not_overridden_by_sync(output_access_fixture, deny_scope):
    f = output_access_fixture
    f.grant(VIEW)
    f.grant(VIEW, deny_scope, effect="deny")
    f.grant(SYNC)
    client = output_client()
    for path in content_paths(f.own.pk, f.job.pk):
        assert client.get(path, auth=f.actor).status_code == 403, path
    assert client.get(f"/projects/{f.other.pk}/output-records", auth=f.actor).status_code == (
        200 if deny_scope == "self" else 403
    )
    assert services.output_sync_allowed(f.actor, f.own)


@pytest.mark.parametrize(
    "view_scope,sync_scope,denied_view,expected",
    [
        ("self", "self", False, {"READ-OWN"}),
        ("self", "all", False, {"READ-OWN", "READ-OTHER"}),
        ("all", "self", True, {"READ-OWN", "READ-OTHER"}),
    ],
)
def test_own_safe_receipts_union_scopes_without_other_initiators(
    output_access_fixture, view_scope, sync_scope, denied_view, expected
):
    f = output_access_fixture
    f.grant(VIEW, view_scope)
    if denied_view:
        f.grant(VIEW, "self", effect="deny")
    f.grant(SYNC, sync_scope)
    selected = services.output_backfill_task_scope(f.actor)
    assert (
        set(
            ProjectOutputSyncJob.objects.filter(pk__in=selected).values_list(
                "project__project_code", flat=True
            )
        )
        == expected
    )
    stranger = User.objects.create_user(username="receipt-other-actor")
    f.job.actor = stranger
    f.job.save(update_fields=["actor"])
    assert not services.output_backfill_task_scope(f.actor).filter(pk=f.job.pk).exists()


@pytest.mark.parametrize("permission", ["change_project", "manage_all_projects"])
@pytest.mark.parametrize("output_access_fixture", ["LEGACY"], indirect=True)
def test_explicit_legacy_management_fallback_is_preserved(output_access_fixture, permission):
    f = output_access_fixture
    f.actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename=permission)
    )
    client = output_client()
    assert client.get(f"/projects/{f.own.pk}/output-records", auth=f.actor).status_code == 200
    assert client.get(f"/projects/{f.other.pk}/output-records", auth=f.actor).status_code == (
        200 if permission == "manage_all_projects" else 403
    )
