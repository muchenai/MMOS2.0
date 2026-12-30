import pytest
from django.contrib.auth import get_user_model
from tests.granular_helpers import activate_granular_permissions, grant_operation
from tests.test_acceptance_v2 import BASE, action, post, setup_v2
from tests.test_project_review import _actor
from tests.test_project_trials import _record_result
from tests.test_rev7_trial_review import complete, trial_setup

from erp_server.project_member_catalog import READS
from modules.annotation import services
from modules.annotation.models import Project, ProjectRoleAssignment
from modules.hr.models import Person
from modules.iam.models import PermissionScope
from modules.integration.models import FileObject

pytestmark = pytest.mark.django_db
PREFIX = "/api/v1/annotation-projects"


@pytest.fixture(autouse=True)
def identity_settings(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def member(admin, project, *, role="PA", permissions=()):
    employee = "MEMBER-" + role
    client = _actor(employee, permissions=permissions)
    person = Person.objects.create(
        name=employee, employee_no=employee, employment_status="EMPLOYED"
    )
    response = post(
        admin,
        "/api/v1/iam/person-links",
        {
            "user_id": client.session["_auth_user_id"],
            "person_id": person.pk,
        },
    )
    assert response.status_code == 200, response.content
    ProjectRoleAssignment.objects.create(project=project, person=person, role=role)
    activate_granular_permissions()
    return client


def delegate(pm, project, *keys, role="PA"):
    project.refresh_from_db()
    for key in keys:
        if key in READS:
            continue
        code = "delegate_project_member_" + key
        if not PermissionScope.objects.filter(
            person=project.pm, permission__codename=code
        ).exists():
            grant_operation(project.pm, "annotation." + code, "self")
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    services.update_project_member_permissions(
        actor,
        project.pk,
        {
            "version": services.project_member_permissions(actor, project.pk)["version"],
            "defaults": {"PA": [], "QA": [], role: list(keys)},
            "members": [],
        },
    )


def test_qa_trial_list_and_detail_are_read_only():
    admin, _, project, trial = trial_setup()
    qa = member(admin, project, role="QA")
    page = qa.get(PREFIX + "/trials")
    assert page.status_code == 200, page.content
    assert [row["trial_id"] for row in page.json()["items"]] == [trial.pk]
    assert qa.get(PREFIX + "/trials/summary").json()["in_progress"] == 1
    detail = qa.get(f"{PREFIX}/projects/{project.pk}/trial")
    assert detail.status_code == 200, detail.content
    assert not detail.json()["can_configure_output"]
    assert not detail.json()["can_record_result"]
    assert not detail.json()["can_record_failure"]
    assert _record_result(qa, trial).status_code == 403


@pytest.mark.parametrize("role", ["PA", "QA"])
def test_stale_trial_grants_cannot_record_but_authorized_review_is_independent(role):
    from django.contrib.auth.models import Permission
    from django.contrib.contenttypes.models import ContentType
    from django.core.exceptions import PermissionDenied

    pmo, pm, project, trial = trial_setup()
    delegated = member(pmo, project, role=role)
    # 升级后权限表仍可能保留已下线的授权项。
    for code in ("delegate_project_member_trial_pass", "delegate_project_member_trial_fail"):
        Permission.objects.get_or_create(
            content_type=ContentType.objects.get_for_model(ProjectRoleAssignment),
            codename=code,
            defaults={"name": code},
        )
        grant_operation(project.pm, f"annotation.{code}", "self")
    project.member_permission_defaults = {role: ["trial_read", "trial_pass", "trial_fail"]}
    project.save(update_fields=["member_permission_defaults"])
    project.role_assignments.filter(role=role).update(
        permission_overrides={"trial_pass": True, "trial_fail": True}
    )
    failure = {
        "result": "FAILURE",
        "failure_reason_code": "SELF_QUALITY_FAIL",
        "responsibility_code": "DELIVERY",
    }
    detail = f"{PREFIX}/projects/{project.pk}/trial"
    for item in (
        delegated.get(detail).json(),
        delegated.get(PREFIX + "/trials").json()["items"][0],
    ):
        assert not item["can_record_failure"] and not item["can_record_result"]
        assert not item["can_record_failure_review"]
    for client in (pm, delegated):
        assert _record_result(client, trial).status_code == 403
        assert _record_result(client, trial, **failure).status_code == 403
        actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
        with pytest.raises(PermissionDenied):
            services.cli_sensitive_preview(
                actor, "trial.result", {"trial_id": trial.pk, "version": trial.version, **failure}
            )
    assert not trial.result_revisions.exists()

    failed = _record_result(pmo, trial, **failure)
    assert failed.status_code == 200, failed.content
    assert failed.json()["status"] == "RETROSPECTIVE"
    assert not failed.json()["can_complete_retrospective"]
    assert complete(delegated, trial, material_url="https://example.com/review").status_code == 403
    if role == "QA":
        delegate(pm, project, "acceptance", role="QA")
        assert delegated.get(PREFIX + "/capabilities").json()["can_initiate_member_acceptance"]
        assert (
            complete(delegated, trial, material_url="https://example.com/review").status_code == 403
        )
    grant_operation(project.pm, "annotation.delegate_project_member_trial_review", "self")
    policy = f"{PREFIX}/projects/{project.pk}/member-permissions"
    response = pm.put(
        policy,
        {
            "version": pm.get(policy).json()["version"],
            "defaults": {"PA": ["trial_review"], "QA": ["trial_review"]},
            "members": [],
        },
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    review = delegated.get(detail).json()
    assert review["can_complete_retrospective"] and not review["revisions"]
    project_detail = f"{PREFIX}/projects/{project.pk}"
    assert delegated.get(project_detail).json()["trial_status"] == "RETROSPECTIVE"
    assert not review["can_record_result"] and not review["can_record_failure"]
    assert complete(delegated, trial, responsibility="需求方").status_code == 422
    finished = complete(delegated, trial, material_url="https://example.com/review")
    assert finished.status_code == 200, finished.content
    assert finished.json()["status"] == "FAILED"
    assert finished.json()["failure_reason_code"] == "SELF_QUALITY_FAIL"
    assert not finished.json()["revisions"]
    assert delegated.get(detail).status_code in {403, 404}
    after_review = delegated.get(project_detail).json()
    assert not after_review["can_view_trial"] and after_review["trial_status"] is None
    assert delegated.get(PREFIX + "/trials").json()["count"] == 0
    assert list(
        trial.result_revisions.order_by("revision").values_list("recorded_by_id", flat=True)
    ) == [int(pmo.session["_auth_user_id"]), int(delegated.session["_auth_user_id"])]


def test_output_self_scope_follows_project_delegation():
    admin, pm, project, trial = trial_setup()
    pa = member(admin, project)
    grant_operation(
        Person.objects.get(employee_no="MEMBER-PA"),
        "annotation.manage_project_output_configuration",
        "self",
    )
    path = f"{PREFIX}/projects/{project.pk}/output-config"
    assert pa.get(path).status_code == 403
    delegate(pm, project, "output_config")
    result = pa.get(path)
    assert result.status_code == 200, result.content
    assert result.json()["can_edit"]
    delegate(pm, project)
    assert pa.get(path).status_code == 403


@pytest.mark.parametrize("role", ["PA", "QA"])
def test_delegated_acceptance_can_submit_own_evidence_withdraw_and_rework(role):
    from modules.audit.models import BusinessOperation

    admin, pm, project, pm_batch, payload = setup_v2()
    Project.objects.filter(pk=project.pk).update(flow_revision=7)
    pa = member(admin, project, role=role)
    if role == "QA":
        assert post(pa, BASE, {**payload, "idempotency_key": "unauthorized"}).status_code == 403
    delegate(pm, project, "acceptance", role=role)
    assert pa.get(PREFIX + "/capabilities").json()["can_initiate_member_acceptance"]
    assert action(pa, pm_batch, "submit").status_code in {403, 404}
    assert pa.get(f"{BASE}/{pm_batch['acceptance_id']}").status_code in {403, 404}
    assert post(pa, BASE, {**payload, "idempotency_key": "foreign-evidence"}).status_code == 403
    file = FileObject.objects.get(pk=payload["evidence_file_id"])
    file.pk = None
    file.uploader_id = pa.session["_auth_user_id"]
    file.storage_key = "test/pa-acceptance.png"
    file.save()
    created = post(pa, BASE, {**payload, "evidence_file_id": file.pk, "idempotency_key": "pa-own"})
    assert created.status_code == 200, created.content
    submitted = action(pa, created.json(), "submit")
    assert submitted.status_code == 200, submitted.content
    event = BusinessOperation.objects.get(action="acceptance.submit")
    assert event.acting_mode == f"{role}_DELEGATED"
    assert event.actor_id == int(pa.session["_auth_user_id"])
    assert event.on_behalf_of_person_id == project.pm_id
    assert not submitted.json()["can_review"]
    assert action(pa, submitted.json(), "review", approve=True).status_code == 403
    withdrawn = action(pa, submitted.json(), "withdraw")
    assert withdrawn.status_code == 200, withdrawn.content
    resubmitted = action(pa, withdrawn.json(), "submit")
    returned = action(admin, resubmitted.json(), "review", approve=False, reason="补证")
    assert returned.status_code == 200, returned.content
    assert action(pa, returned.json(), "submit").status_code == 200
    page = pa.get(BASE, {"project_id": project.pk}).json()
    assert [row["acceptance_id"] for row in page["items"]] == [created.json()["acceptance_id"]]
    delegate(pm, project)
    assert pa.get(f"{BASE}/{created.json()['acceptance_id']}").status_code in {403, 404}


def test_member_acceptance_progress_omits_amount_attachments_and_raw_snapshots():
    admin, _, project, batch, _ = setup_v2()
    qa = member(admin, project, role="QA")
    page = qa.get(f"{PREFIX}/projects/{project.pk}/member-progress/acceptance")
    assert page.status_code == 200, page.content
    item = page.json()["items"][0]
    assert item["status"] == "DRAFT"
    assert set(item) == {"id", "label", "status", "updated_at"}
    assert qa.get(f"{BASE}/{batch['acceptance_id']}").status_code in {403, 404}


def test_acceptance_quote_respects_project_grant_and_explicit_company_veto():
    from django.core.exceptions import PermissionDenied
    from django.utils import timezone

    from modules.annotation.models import AcceptanceBatch, ProjectQuote

    admin, pm, project, _, payload = setup_v2()
    pa = member(admin, project)
    actor = get_user_model().objects.get(pk=pa.session["_auth_user_id"])
    person = Person.objects.get(employee_no="MEMBER-PA")
    batch = AcceptanceBatch.objects.create(
        project=project,
        recorded_by=actor,
        sequence=2,
        workflow_version=2,
        amount="11",
        title="成员验收",
        evidence_file_id=payload["evidence_file_id"],
        material_url="https://example.com/private",
    )
    revision = project.trial.result_revisions.create(
        revision=1, result="SUCCESS", recorded_by=actor, recorded_at=timezone.now()
    )
    ProjectQuote.objects.create(
        project=project,
        trial_result_revision=revision,
        round=1,
        created_by_id=pm.session["_auth_user_id"],
        submitted_by=actor,
        submitted_at=timezone.now(),
        status="SUCCEEDED",
        is_legacy=False,
        unit_price="53",
        pricing_method="计件",
    )

    def unit_price():
        return pa.get(f"{BASE}/{batch.pk}").json()["source"]["unit_price"]

    delegate(pm, project, "acceptance")
    assert unit_price() is None
    delegate(pm, project, "acceptance", "quote")
    assert unit_price() == "53.000000"
    for code in (
        "annotation.view_project",
        "annotation.view_acceptance",
        "annotation.view_settlement_summary",
    ):
        grant_operation(person, code, "all")
    assert unit_price() == "53.000000"
    grant_operation(person, "annotation.view_quotation", "all", effect="deny")
    assert unit_price() is None
    detail = pa.get(f"{BASE}/{batch.pk}").json()
    assert detail["evidence_file_id"] is None
    assert detail["material_url"] == ""
    assert detail["revisions"] == []
    edited = pa.patch(
        f"{BASE}/{batch.pk}",
        {
            "version": detail["version"],
            "amount": "11",
            "evidence_file_id": None,
            "material_url": "",
            "remarks": "补充说明",
        },
        content_type="application/json",
    )
    assert edited.status_code == 200, edited.content
    batch.refresh_from_db()
    assert batch.evidence_file_id == payload["evidence_file_id"]
    assert batch.material_url == "https://example.com/private"
    with pytest.raises(PermissionDenied):
        services.project_file_access(
            actor, project.pk, purpose="EVIDENCE", file_id=payload["evidence_file_id"]
        )
    assert (
        services.project_settlement_summary(actor, project.pk)["acceptance_source"]["unit_price"]
        is None
    )


@pytest.fixture(params=["PA", "QA"])
def recruitment_member(settings, request):
    from django.utils import timezone
    from tests.test_recruitment_requests import form_values

    from modules.hr.models import EmploymentAssignment
    from modules.organization.models import Organization, Position

    admin, pm, project, _ = trial_setup()
    Project.objects.filter(pk=project.pk).update(status="OPERATING")
    other = Project.objects.create(
        project_code="OTHER-PROJECT",
        pm=project.pm,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        project_name="其他项目",
        customer=project.customer,
        status="OPERATING",
    )
    role = request.param
    pa = member(admin, project, role=role)
    delegate(pm, project, "recruitment", role=role)
    person = Person.objects.get(employee_no="MEMBER-" + role)
    company = Organization.objects.create(
        organization_code="COMP", organization_name="招聘公司", organization_type="COMPANY"
    )
    department = Organization.objects.create(
        organization_code="DEP",
        organization_name="行政与职场运营部",
        company=company,
        parent=company,
    )
    position = Position.objects.create(
        position_code="POS",
        position_name="标注员",
        company=company,
        department=department,
        validity_mode="ALWAYS_ENABLED",
    )
    Person.objects.filter(pk=person.pk).update(company=company)
    EmploymentAssignment.objects.create(
        person=person,
        organization=department,
        company=company,
        position=position,
        effective_from=timezone.localdate(),
    )
    settings.RECRUITMENT_WORK_LOCATIONS = [{"id": 1, "name": "线上"}]
    form = {
        **form_values(),
        "department_id": department.pk,
        "position_id": position.pk,
        "ownership_type": "PROJECT",
        "ownership_id": project.pk,
    }
    path = "/api/v1/hr/recruitment-requests"
    command = {
        "form": form,
        "source": "PROJECT",
        "idempotency_key": "member",
        "context_project_id": project.pk,
    }
    return pa, pm, project, other, department, form, path, command


def test_unified_recruitment_delegate_is_scoped_to_project_and_own_form(recruitment_member):
    from modules.hr.models import RecruitmentRequest

    pa, pm, project, other, department, form, path, command = recruitment_member
    options = pa.get(path + "/options", {"project_id": project.pk})
    assert options.status_code == 200, options.content
    assert options.json()["ownerships"] == [
        {"type": "PROJECT", "id": project.pk, "name": project.project_name, "department_id": None}
    ]
    assert options.json()["capabilities"]["can_submit"]
    assert pa.get(path + "/options").status_code == 403
    assert (
        post(
            pa,
            path,
            {**command, "context_project_id": other.pk, "form": {**form, "ownership_id": other.pk}},
        ).status_code
        == 403
    )
    assert (
        post(
            pa,
            path,
            {
                **command,
                "form": {**form, "ownership_type": "DEPARTMENT", "ownership_id": department.pk},
            },
        ).status_code
        == 422
    )
    created = post(pa, path, command)
    assert created.status_code == 200, created.content
    pk = created.json()["id"]
    assert not created.json()["capabilities"]["can_review"]
    assert (
        post(
            pa,
            f"{path}/{pk}/review",
            {"version": 1, "decision": "REJECTED", "reason": "补证", "idempotency_key": "review"},
        ).status_code
        == 403
    )
    RecruitmentRequest.objects.filter(pk=pk).update(status="REJECTED")
    row = RecruitmentRequest.objects.select_related("applicant_person").get(pk=pk)
    view = grant_operation(row.applicant_person, "hr.view_recruitment_requests", "self")
    for item in (pa.get(path).json()["items"][0], pa.get(f"{path}/{pk}").json()):
        assert not item["capabilities"]["can_submit"]
        assert not item["capabilities"]["can_resubmit"]
    independent = {**command, "version": 1, "idempotency_key": "hr-rework"}
    independent.pop("context_project_id")
    assert post(pa, f"{path}/{pk}/resubmit", independent).status_code == 403
    view.delete()
    detail = pa.get(f"{path}/{pk}", {"project_id": project.pk})
    assert detail.json()["capabilities"]["can_resubmit"]
    assert (
        post(
            pa, f"{path}/{pk}/resubmit", {**command, "version": 1, "idempotency_key": "rework"}
        ).status_code
        == 200
    )
    assert [row["id"] for row in pa.get(path, {"project_id": project.pk}).json()["items"]] == [pk]
    delegate(pm, project)
    assert pa.get(f"{path}/{pk}").status_code in {403, 404}


def test_progress_only_member_can_read_another_applicants_status_until_revoked(recruitment_member):
    from datetime import timedelta

    from django.utils import timezone

    from modules.hr.models import RecruitmentRequest

    client, pm, project, other, department, form, path, _ = recruitment_member
    assignment = project.role_assignments.get(role__in=["PA", "QA"])
    delegate(pm, project, "recruitment_read", role=assignment.role)
    now = timezone.now()
    row = RecruitmentRequest.objects.create(
        applicant_id=pm.session["_auth_user_id"],
        applicant_person=project.pm,
        department=department,
        position_id=form["position_id"],
        project=project,
        source="PROJECT",
        ownership_type="PROJECT",
        ownership_id=project.pk,
        headcount=1,
        deadline=timezone.localdate() + timedelta(days=7),
        idempotency_key="pm-progress",
        request_hash="pm-progress",
        submitted_at=now,
        latest_submitted_at=now,
    )
    link = f"{PREFIX}/projects/{project.pk}/member-progress/recruitment"
    response = client.get(link)
    assert response.status_code == 200 and response.json()["count"] == 1
    item = response.json()["items"][0]
    assert item["id"] == row.pk and item["status"] == "PENDING_REVIEW"
    assert str(row.pk) in item["label"] and "snapshot" not in item and "form" not in item
    denied = client.get(f"{PREFIX}/projects/{other.pk}/member-progress/recruitment")
    assert denied.status_code in {403, 404}
    assert client.get(f"{path}/{row.pk}", {"project_id": project.pk}).status_code in {403, 404}
    assert client.get(path + "/options", {"project_id": project.pk}).status_code == 403
    delegate(pm, project, role=assignment.role)
    assert client.get(link).status_code in {403, 404}


def test_trial_recruitment_delegation_resolves_context_before_checking_permission(
    recruitment_member,
):
    from modules.hr.models import RecruitmentRequest

    pa, pm, project, other, _, form, path, _ = recruitment_member
    Project.objects.filter(pk=project.pk).update(status="TRIAL")
    trial = project.trial
    command = {
        "source": "TRIAL",
        "form": form,
        "context_trial_id": trial.pk,
        "idempotency_key": "trial-member",
    }
    options = pa.get(path + "/options", {"trial_id": trial.pk})
    assert options.status_code == 200 and options.json()["capabilities"]["can_submit"]
    assert post(pa, path, {**command, "context_project_id": other.pk}).status_code == 422
    assert (
        post(pa, path, {**command, "form": {**form, "ownership_id": other.pk}}).status_code == 422
    )
    saved = post(pa, path, command)
    assert saved.status_code == 200, saved.content
    row = RecruitmentRequest.objects.get(pk=saved.json()["id"])
    assert (row.project_id, row.trial_id) == (project.pk, trial.pk)
    assert post(pa, path, command).json()["id"] == row.pk
    assert row.deliveries.count() == 1
    row.status = "REJECTED"
    row.save(update_fields=["status"])
    assert pa.get(f"{path}/{row.pk}", {"project_id": project.pk}).json()["capabilities"][
        "can_resubmit"
    ]
    stale = post(
        pa,
        f"{path}/{row.pk}/resubmit",
        {**command, "version": 2, "idempotency_key": "trial-stale"},
    )
    assert stale.status_code == 409 and row.deliveries.count() == 1
    revised = post(
        pa,
        f"{path}/{row.pk}/resubmit",
        {**command, "version": 1, "idempotency_key": "trial-revised"},
    )
    assert revised.status_code == 200 and revised.json()["trial_id"] == trial.pk
    role = ProjectRoleAssignment.objects.get(
        project=project, person_id=row.applicant_person_id
    ).role
    delegate(pm, project, "recruitment_read", role=role)
    assert post(pa, path, command).status_code == 403
    assert pa.get(f"{path}/{row.pk}", {"project_id": project.pk}).status_code == 404
    progress = pa.get(f"{PREFIX}/projects/{project.pk}/member-progress/recruitment")
    assert progress.status_code == 200 and progress.json()["items"][0]["id"] == row.pk
    assert RecruitmentRequest.objects.filter(project=project).count() == 1


def test_previous_failure_workflow_forbids_registration_even_with_review_access():
    pmo, pm, project, trial = trial_setup()
    Project.objects.filter(pk=project.pk).update(flow_revision=1)
    pa = member(pmo, project)
    delegate(pm, project, "trial_review")
    payload = dict(result="FAILURE", failure_reason="质量问题", retrospective_content="补充培训")
    assert _record_result(pa, trial, **payload).status_code == 403
    completed = _record_result(pmo, trial, **payload)
    assert completed.status_code == 200, completed.content
    assert completed.json()["status"] == "FAILED"
    assert completed.json()["project_status"] == "ENDED"


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("resubmit", [False, True])
def test_recruitment_write_rechecks_project_revocation_after_lock(recruitment_member, resubmit):
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue
    from time import monotonic, sleep

    from django.core.exceptions import PermissionDenied
    from django.db import close_old_connections, connection, connections, transaction
    from django.http import Http404

    from modules.hr import services as hr
    from modules.hr.models import RecruitmentRequest
    from modules.organization.services import lock_structure_mutation

    pa, _, project, _, _, _, path, command = recruitment_member
    row_id = None
    if resubmit:
        row_id = post(pa, path, command).json()["id"]
        RecruitmentRequest.objects.filter(pk=row_id).update(status="REJECTED")
        command = {**command, "version": 1, "idempotency_key": "retry"}
    actor_id = pa.session["_auth_user_id"]
    pid = Queue()

    def write():
        close_old_connections()
        try:
            actor = get_user_model().objects.get(pk=actor_id)
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pid.put(cursor.fetchone()[0])
            try:
                if resubmit:
                    hr.resubmit_recruitment_request(actor, row_id, command)
                else:
                    hr.submit_recruitment_request(actor, command)
            except (PermissionDenied, Http404):
                return False
            return True
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic(), connection.cursor() as cursor:
            lock_structure_mutation()
            Project.objects.select_for_update().get(pk=project.pk)
            ProjectRoleAssignment.objects.filter(project=project).delete()
            future = pool.submit(write)
            worker = pid.get(timeout=8)
            deadline = monotonic() + 10
            while not future.done():
                cursor.execute("SELECT cardinality(pg_blocking_pids(%s))", [worker])
                if cursor.fetchone()[0]:
                    break
                if monotonic() > deadline:
                    pytest.fail("worker did not reach the permission write")
                sleep(0.03)
        assert future.result(timeout=12) is False
    if resubmit:
        assert RecruitmentRequest.objects.get(pk=row_id).status == "REJECTED"
    else:
        assert not RecruitmentRequest.objects.filter(project=project).exists()


def test_pa_output_self_reads_honor_read_switch_while_attendance_follows_role():
    from django.core.exceptions import PermissionDenied

    from modules.annotation.use_cases.output_access import output_fact_project
    from modules.annotation.use_cases.output_queries import output_projects

    admin, pm, project, _ = trial_setup()
    client = member(admin, project)
    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    person = Person.objects.get(employee_no="MEMBER-PA")
    for code in ("view_project_output", "view_monthly_attendance"):
        grant_operation(person, "annotation." + code, "self")
    other = Project.objects.create(
        project_code="OTHER-PA",
        project_name="其他项目",
        customer=project.customer,
        pm=project.pm,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )
    ProjectRoleAssignment.objects.create(project=other, role="PA", person=person)
    unrelated = Project.objects.create(
        project_code="UNRELATED-PA",
        project_name="无角色项目",
        customer=project.customer,
        pm=project.pm,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )
    delegate(pm, project)
    # The PM's per-project read switch gates PA output reads.
    with pytest.raises(PermissionDenied):
        output_fact_project(actor, project.pk)
    assert output_fact_project(actor, other.pk).pk == other.pk
    assert {p["project_id"] for p in output_projects(actor, {})["items"]} == {other.pk}

    def month_projects():
        targets = services.attendance_month_targets(
            actor, {"owner_pm_id": project.pm_id, "month": "2026-11"}
        )
        return {row["target_id"] for row in targets["items"] if row["target_type"] == "PROJECT"}

    # PA 的月表范围按负责项目核对，不继承产出页面的读取开关。
    assert month_projects() == {project.pk, other.pk}
    for code in ("view_project_output", "view_monthly_attendance"):
        grant_operation(person, "annotation." + code, "all")
    assert output_fact_project(actor, project.pk).pk == project.pk
    assert unrelated.pk not in month_projects()
    grant_operation(person, "annotation.view_attendance_month_summary", "all")
    assert unrelated.pk in month_projects()


def test_delegated_recruitment_member_sees_own_initiated_todo(recruitment_member):
    from modules.approval.use_cases.todos import todos

    pa, pm, project, _, _, _, path, command = recruitment_member
    created = post(pa, path, command)
    assert created.status_code == 200, created.content
    pk = created.json()["id"]
    actor = get_user_model().objects.get(pk=pa.session["_auth_user_id"])
    initiated = todos(actor, tab="INITIATED")
    assert [row["recruitment_request_id"] for row in initiated["items"]] == [pk]
    delegate(pm, project)
    assert todos(actor, tab="INITIATED")["items"] == []
