from datetime import timedelta

import pytest
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.annotation.models import (
    Customer,
    Project,
    ProjectRequirement,
    ProjectRoleAssignment,
)
from modules.hr import services
from modules.hr.models import (
    Candidate,
    CandidateSourceRecord,
    CandidateTrainingWriteback,
    PendingOnboarding,
)
from modules.hr.tests.test_project_training_214 import DAY, NOW
from modules.hr.use_cases import training_checkouts, training_effects, training_reminders
from modules.hr.use_cases.formal_candidate_intake import training_scope_confirmation
from modules.iam.models import FeishuIdentity
from modules.integration import services as integration
from modules.organization.models import CompanyCalendarDay, Organization

SOURCE = "candidate-qa"


def _login(client, actor):
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()


def _create_project_env(settings, monkeypatch):
    activate_granular_permissions()
    settings.HR_ONBOARDING_ENABLED = True
    monkeypatch.setattr(training_checkouts.timezone, "now", lambda: NOW)
    monkeypatch.setattr(training_effects, "_enqueue", lambda pk: None)
    monkeypatch.setattr(training_reminders, "_enqueue_notice", lambda pk: None)
    monkeypatch.setattr(integration, "active_candidate_number_scope_digest", lambda: "b" * 64)

    company = Organization.objects.create(
        organization_code="ISO-CO", organization_name="公司", organization_type="COMPANY"
    )
    customer = Customer.objects.create(customer_code="ISO-CUST", customer_name="客户")
    requirement = ProjectRequirement.objects.create(name="隔离改造需求", customer=customer)

    pm_user, pm_person = create_ready_actor(settings, suffix="iso-pm")
    deputy_user, deputy_person = create_ready_actor(settings, suffix="iso-deputy")
    mentor_user, mentor_person = create_ready_actor(settings, suffix="iso-mentor")
    pa_user, pa_person = create_ready_actor(settings, suffix="iso-pa")
    qa_user, qa_person = create_ready_actor(settings, suffix="iso-qa")
    hr_user, hr_person = create_ready_actor(settings, suffix="iso-hr")

    for i in range(25):
        day = DAY + timedelta(days=i)
        CompanyCalendarDay.objects.create(
            company=company, day=day, is_working_day=day.weekday() < 5, updated_by=hr_user
        )

    grant_operation(pm_person, "annotation.view_project", "self")
    grant_operation(pm_person, "hr.assess_onboarding_candidates", "all")
    grant_operation(pm_person, "annotation.delegate_project_member_training_assess", "self")
    grant_operation(deputy_person, "annotation.view_project", "all")
    grant_operation(deputy_person, "hr.assess_onboarding_candidates", "all")
    grant_operation(mentor_person, "annotation.view_project", "all")
    grant_operation(mentor_person, "hr.assess_onboarding_candidates", "all")
    grant_operation(qa_person, "annotation.view_project", "all")
    grant_operation(hr_person, "annotation.view_project", "all")
    grant_operation(hr_person, "hr.view_onboarding_candidates", "all")
    grant_operation(hr_person, "hr.assess_onboarding_candidates", "all")
    grant_operation(hr_person, "hr.manage_onboarding_candidate_scope", "all")

    project = Project.objects.create(
        project_code="ISO-P1",
        project_name="本项目",
        pm=pm_person,
        deputy_pm=deputy_person,
        mentor_pm=mentor_person,
        status="OPERATING",
        customer=customer,
        requirement=requirement,
        is_legacy=False,
    )
    other_project = Project.objects.create(
        project_code="ISO-P2",
        project_name="他项目",
        pm=hr_person,
        status="OPERATING",
        customer=customer,
        requirement=requirement,
        is_legacy=False,
    )
    pa_assign = ProjectRoleAssignment.objects.create(project=project, person=pa_person, role="PA")
    pa_assign.permission_overrides = {"training_assess": True}
    pa_assign.save(update_fields=["permission_overrides"])
    ProjectRoleAssignment.objects.create(project=project, person=qa_person, role="QA")

    def make_candidate(
        key,
        name,
        target_project,
        *,
        number,
        phone="13900001111",
        with_checkout=True,
        intention="participate",
        disposition="internal",
    ):
        snapshot = {
            "name": name,
            "phone": phone,
            "id_number": "110101199901011234",
            "salary": "8000",
            "bank_account": "6222021234567890",
            "recruitment_number": number,
            "recruitment_link": "ready",
            "role": "标注员",
            "work_location": "西安",
            "project": target_project.project_name if target_project else "",
            "arrival_date": DAY.isoformat(),
            "first_day_status": "待确定",
        }
        candidate = Candidate.objects.create(
            source_key=f"feishu-candidate:{SOURCE}:{key}",
            training_project=target_project,
            details={
                **snapshot,
                "training_flow": "project_v1",
                "training_scope_confirmation": training_scope_confirmation(
                    snapshot, (target_project.pk, None)
                ),
            },
        )
        CandidateSourceRecord.objects.create(
            source=SOURCE,
            record_id=key,
            candidate=candidate,
            snapshot=snapshot,
            disposition=disposition,
            number_verified_at=NOW,
            number_scope_digest="b" * 64,
        )
        if with_checkout:
            services.submit_training_checkout(
                {
                    "app_id": "granular-tests",
                    "tenant_key": "test-tenant",
                    "open_id": f"ou_{key}",
                },
                name=name,
                phone=phone,
                training_location="线上培训",
                intention=intention,
                decline_reason="个人原因放弃" if intention == "decline" else "",
                language="",
            )
            candidate.refresh_from_db()
        return candidate

    return {
        "project": project,
        "other_project": other_project,
        "pm": pm_user,
        "deputy": deputy_user,
        "mentor": mentor_user,
        "pa": pa_user,
        "qa": qa_user,
        "hr": hr_user,
        "make_candidate": make_candidate,
    }


@pytest.mark.django_db
def test_global_candidate_repo_isolated_from_pm_and_project_members(client, settings, monkeypatch):
    env = _create_project_env(settings, monkeypatch)
    cand = env["make_candidate"]("c1", "测试新人甲", env["project"], number="R-ISO-01")

    for actor in (env["pm"], env["deputy"], env["mentor"], env["pa"], env["qa"]):
        _login(client, actor)
        caps = client.get("/api/v1/annotation-projects/capabilities")
        assert caps.status_code == 200
        ops = caps.json()["operations"]
        assert ops["hr.view_onboarding_candidates"] is False
        assert ops["hr.view_formal_candidate_register"] is False
        assert client.get("/api/v1/hr/candidates").status_code == 403
        assert client.get(f"/api/v1/hr/candidates/{cand.pk}").status_code == 403
        assert (
            client.get(
                f"/api/v1/hr/candidates/{cand.pk}/attachments/resume_attachment/{'a' * 64}"
            ).status_code
            == 403
        )

    _login(client, env["hr"])
    hr_caps = client.get("/api/v1/annotation-projects/capabilities").json()["operations"]
    assert hr_caps["hr.view_onboarding_candidates"] is True
    assert client.get("/api/v1/hr/candidates").status_code == 200
    assert client.get(f"/api/v1/hr/candidates/{cand.pk}").status_code == 200


@pytest.mark.django_db
def test_project_candidates_scope_sanitization_and_filters(client, settings, monkeypatch):
    env = _create_project_env(settings, monkeypatch)
    c_training = env["make_candidate"](
        "t1", "在训候选人", env["project"], number="R-ISO-10", phone="13900001001"
    )
    c_pending = env["make_candidate"](
        "p1",
        "待签退候选人",
        env["project"],
        number="R-ISO-11",
        phone="13900001002",
        with_checkout=False,
    )
    c_declined = env["make_candidate"](
        "d1",
        "放弃候选人",
        env["project"],
        number="R-ISO-12",
        phone="13900001003",
        intention="decline",
    )
    _external = env["make_candidate"](
        "ext1",
        "外部人员候选",
        env["project"],
        number="R-ISO-13",
        phone="13900001004",
        with_checkout=False,
        disposition="external",
    )
    c_other = env["make_candidate"](
        "o1", "其他项目新人", env["other_project"], number="R-ISO-99", phone="13900001099"
    )

    # QA viewer without training_assess / PM authority gets 403 on project candidates.
    _login(client, env["qa"])
    assert client.get(f"/api/v1/hr/projects/{env['project'].pk}/candidates").status_code == 403

    # PM / deputy_pm / mentor_pm / PA(training_assess) can view own project
    # without hr.view_onboarding_candidates.
    for actor in (env["pm"], env["deputy"], env["mentor"], env["pa"]):
        _login(client, actor)
        resp = client.get(f"/api/v1/hr/projects/{env['project'].pk}/candidates")
        assert resp.status_code == 200, (actor.username, resp.content)
        payload = resp.json()
        assert payload["counts"] == {
            "all": 3,
            "pending": 1,
            "training": 1,
            "passed": 0,
            "eliminated": 0,
            "abandoned": 1,
        }
        returned_ids = {item["candidate_id"] for item in payload["items"]}
        assert returned_ids == {c_training.pk, c_pending.pk, c_declined.pk}
        assert c_other.pk not in returned_ids
        # Sensitive PII/salary/bank/attachment fields must never leak.
        for item in payload["items"]:
            forbidden = {
                "phone",
                "mobile",
                "id_number",
                "salary",
                "bank_account",
                "attachments",
                "snapshot",
                "material_intake_id",
            }
            assert forbidden.isdisjoint(item.keys())
            assert item["onboarding_id"] is None

    # Verify search and status filtering.
    _login(client, env["pa"])
    filtered = client.get(
        f"/api/v1/hr/projects/{env['project'].pk}/candidates",
        {"status": "pending", "q": "R-ISO-11"},
    )
    assert filtered.status_code == 200
    assert [item["candidate_id"] for item in filtered.json()["items"]] == [c_pending.pk]

    # Cross-project isolation on candidate endpoints and project list.
    assert client.get(f"/api/v1/hr/projects/{env['other_project'].pk}/candidates").status_code in (
        403,
        404,
    )
    assert client.get(f"/api/v1/hr/candidates/{c_other.pk}/project-training").status_code == 403
    assert (
        client.post(
            f"/api/v1/hr/candidates/{c_other.pk}/project-assessment",
            data={"outcome": "passed", "expected_version": 1},
            content_type="application/json",
        ).status_code
        == 403
    )


@pytest.mark.django_db
def test_pm_assess_writeback_retry_and_terminal_project_guard(client, settings, monkeypatch):
    env = _create_project_env(settings, monkeypatch)
    cand_pass = env["make_candidate"](
        "pass1", "通过候选人", env["project"], number="R-ISO-20", phone="13900002001"
    )
    cand_term = env["make_candidate"](
        "term1", "终态项目候选人", env["project"], number="R-ISO-21", phone="13900002002"
    )

    _login(client, env["deputy"])
    detail = client.get(f"/api/v1/hr/candidates/{cand_pass.pk}/project-training")
    assert detail.status_code == 200
    assert detail.json()["project_training"]["can_assess"] is True

    assessed = client.post(
        f"/api/v1/hr/candidates/{cand_pass.pk}/project-assessment",
        data={"outcome": "passed", "expected_version": 1, "day": 1},
        content_type="application/json",
    )
    assert assessed.status_code == 200, assessed.content
    assert assessed.json()["state"] == "passed"
    cand_pass.refresh_from_db()
    onboarding_id = cand_pass.details["local_training"]["day_2"]["onboarding_id"]
    assert onboarding_id is not None
    assert PendingOnboarding.objects.filter(pk=onboarding_id).exists()

    # Simulate failed writeback and verify deputy_pm can retry without
    # global candidate repo permission.
    wb = (
        CandidateTrainingWriteback.objects.filter(candidate=cand_pass).order_by("-revision").first()
    )
    assert wb is not None
    wb.state = "failed"
    wb.error_code = "feishu_timeout"
    wb.save(update_fields=["state", "error_code"])

    listing = client.get(
        f"/api/v1/hr/projects/{env['project'].pk}/candidates", {"status": "passed"}
    )
    assert listing.status_code == 200
    item = listing.json()["items"][0]
    assert item["can_retry_writeback"] is True
    assert item["writeback_error"] == "feishu_timeout"

    retried = client.post(f"/api/v1/hr/candidates/{cand_pass.pk}/training-writeback/retry")
    assert retried.status_code == 200
    assert retried.json()["writeback_state"] == "pending"

    # Terminal project: read-only visible, writes forbidden.
    env["project"].status = "CLOSED"
    env["project"].save(update_fields=["status"])
    _login(client, env["pm"])
    closed_list = client.get(f"/api/v1/hr/projects/{env['project'].pk}/candidates")
    assert closed_list.status_code == 200
    assert closed_list.json()["is_terminal"] is True
    term_item = next(
        row for row in closed_list.json()["items"] if row["candidate_id"] == cand_term.pk
    )
    assert term_item["can_assess"] is False
    assert term_item["can_update_status"] is False
    assert (
        client.post(
            f"/api/v1/hr/candidates/{cand_term.pk}/project-assessment",
            data={"outcome": "passed", "expected_version": 1},
            content_type="application/json",
        ).status_code
        == 403
    )
