from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, close_old_connections, connection
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.annotation.models import Customer, Project
from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.candidate_sample_schemas import OnboardingPreparationInput
from modules.hr.candidate_schemas import CandidatePageQuery
from modules.hr.models import (
    Candidate,
    CandidateNumberCounter,
    CandidateNumberReservation,
    CandidateSourceRecord,
    PendingOnboarding,
    Person,
)
from modules.hr.use_cases import candidate_training
from modules.iam.models import FeishuIdentity, LoginGrant, UserPersonLink
from modules.integration import services as integration_services
from modules.organization.models import Organization, Position, WorkLocation

SOURCE = "a" * 64
TODAY = date(2026, 11, 17)
_DEFAULT_SOURCE_VERSION = object()


@pytest.fixture(autouse=True)
def formal_enabled(settings):
    settings.HR_ONBOARDING_ENABLED = True
    settings.HR_ONBOARDING_SIMULATION_ENABLED = False
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["verified-tenant"]


def user_with(django_user_model, username, *codes):
    user = django_user_model.objects.create_user(username=username)
    user.user_permissions.add(
        *Permission.objects.filter(content_type__app_label="hr", codename__in=codes)
    )
    return user


def submit(
    record_id,
    *,
    batch=1,
    number="REC-1",
    mode="regular",
    is_part_time=False,
    number_status="incomplete",
    scope=None,
    observed_at=None,
    source_modified_ms=_DEFAULT_SOURCE_VERSION,
    **values,
):
    if source_modified_ms is _DEFAULT_SOURCE_VERSION:
        source_modified_ms = (
            int(observed_at.timestamp() * 1000) if observed_at else 1_800_000_000_000 + batch
        )
    return services.apply_formal_candidate_observation(
        source=SOURCE,
        record_id=record_id,
        batch_id=batch,
        mapping_version=1,
        observed_at=observed_at or timezone.now(),
        source_modified_ms=source_modified_ms,
        snapshot={
            "name": "候选同名",
            "role": "工程师",
            "arrival_date": TODAY.isoformat(),
            "first_day_status": "培训中",
            "recruitment_number": number,
            **values,
        },
        is_part_time=is_part_time,
        kind=mode,
        business_date=TODAY,
        conditions={},
        scope_map=scope or {"projects": {}, "departments": {}},
        number_status=number_status,
        number_scope_digest="b" * 64,
    )


def initialize(entries=()):
    return services.initialize_candidate_numbers(
        entries=list(entries), reference="approved-isolated-inventory", digest="c" * 64, apply=True
    )


@pytest.mark.django_db(transaction=True)
def test_postgres_concurrent_reads_reserve_once_and_keep_legacy_numbers():
    assert connection.vendor == "postgresql"
    Person.objects.create(name="历史离职人员", employee_no="MCE00000070", employment_status="LEFT")
    assert (
        initialize(
            [
                {"employee_no": "MCE00000078", "source_key": f"feishu-candidate:{SOURCE}:recOld"},
                {"employee_no": "MCE00000080"},
            ]
        )["max_sequence"]
        == 80
    )
    gate = Barrier(4)

    def import_row(record_id):
        close_old_connections()
        try:
            gate.wait(timeout=8)
            submit(record_id, number=None)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(import_row, ["recA", "recA", "recA", "recB"]))
    submit("recOld", number=None)
    submit("recPart", is_part_time=True)
    submit("recUnknown", is_part_time=None)
    numbers = dict(Candidate.objects.values_list("source_key", "details__employee_no"))
    assert len(numbers) == 3
    assert numbers[f"feishu-candidate:{SOURCE}:recOld"] == "MCE00000078"
    assert {numbers[f"feishu-candidate:{SOURCE}:rec{suffix}"] for suffix in ("A", "B")} == {
        "MCE00000081",
        "MCE00000082",
    }
    assert CandidateNumberCounter.objects.get().high_water == 82
    assert CandidateNumberReservation.objects.filter(source_key__isnull=False).count() == 3
    assert set(
        CandidateSourceRecord.objects.filter(candidate__isnull=True).values_list(
            "disposition", flat=True
        )
    ) == {"external", "review"}


@pytest.mark.django_db
def test_inventory_conflict_blocks_new_numbers_and_reserved_number_cannot_be_taken(
    settings, django_user_model
):
    hr = user_with(django_user_model, "numbers-hr", "manage_people")
    person = Person.objects.create(name="旧人员", employee_no="MCE00000042")
    inventory = [{"employee_no": "MCE42"}]
    report = initialize(inventory)
    assert report["state"] == "blocked"
    assert report["conflicts"] == 1
    assert not CandidateNumberCounter.objects.get().initialized_at
    submit("recWaiting")
    row = CandidateSourceRecord.objects.get()
    assert "number_inventory_pending" in row.issues
    assert row.candidate.details.get("employee_no") is None
    assert (
        initialize([{"employee_no": person.employee_no, "person_id": person.pk}])["max_sequence"]
        == 42
    )
    submit("recWaiting", mode="refresh", batch=2)
    row.refresh_from_db()
    number = row.candidate.details["employee_no"]
    assert number == "MCE00000043"
    with pytest.raises(HttpError, match="员工编号已占用"):
        services.save_person(hr, {"employee_no": number, "name": "其他人员"})
    assert not Person.objects.filter(employee_no=number).exists()


@pytest.mark.django_db
def test_inventory_reconciles_existing_number_reservations():
    person = Person.objects.create(name="已有预留人员", employee_no="MCE00000042")
    source_key = f"feishu-candidate:{SOURCE}:recExisting"
    reservation = CandidateNumberReservation.objects.create(
        employee_no=person.employee_no,
        sequence=42,
        source_key=source_key,
        person=person,
    )

    result = initialize(
        [{"employee_no": person.employee_no, "person_id": person.pk, "source_key": source_key}]
    )

    assert result["state"] == "initialized"
    assert result["conflicts"] == 0
    assert CandidateNumberReservation.objects.get(pk=reservation.pk).person_id == person.pk
    assert CandidateNumberReservation.objects.count() == 1


@pytest.mark.django_db
def test_training_fact_and_binding_survive_failure_number_correction_and_stale_sources(
    django_user_model, monkeypatch, settings
):
    initialize()
    monkeypatch.setattr(
        integration_services, "active_candidate_number_scope_digest", lambda: "b" * 64
    )
    hr = user_with(
        django_user_model,
        "candidate-hr",
        "view_candidate",
        "change_candidate",
        "manage_candidate_training_scope",
        "view_pendingonboarding",
        "add_pendingonboarding",
        "change_pendingonboarding",
    )
    submit("recA", number=None)
    candidate = Candidate.objects.get()
    services.record_local_training_pass(hr, candidate.pk, day=1)
    result = services.record_local_training_pass(hr, candidate.pk, day=2)
    assert result["onboarding_link_issue"] == "number_missing"
    original_pass = result["passed_at"]
    receipt = services.receive_verified_onboarding_material(
        source_submission_key="receipt-1", recruitment_number="REC-FIXED"
    )

    with monkeypatch.context() as patch:

        def unavailable(*args, **kwargs):
            raise DatabaseError("forced link failure")

        patch.setattr(candidate_training, "_link_passed_training", unavailable)
        submit(
            "recA",
            mode="refresh",
            batch=2,
            number="REC-FIXED",
            number_status="ready",
            first_day_status="通过",
            second_day_status="培训中退出",
        )
    candidate.refresh_from_db()
    assert candidate.details["local_training"]["day_2"]["passed_at"] == original_pass
    assert not PendingOnboarding.objects.exists()

    services.retry_formal_training_link(hr, candidate.pk)
    case = PendingOnboarding.objects.get()
    receipt.refresh_from_db()
    assert receipt.candidate_id == candidate.pk
    assert receipt.onboarding_id == case.pk
    assert case.details["feishu_account_creation_required"]
    assert case.details["local_account"]["status"] == "pending"
    settings.HR_ONBOARDING_SIMULATION_ENABLED = True
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    with pytest.raises(HttpError, match="正式入职办理"):
        services.simulate_local_onboarding_account(hr, case.pk, stage="create")
    with pytest.raises(HttpError, match="未找到已补采"):
        services.verify_local_recruitment_number(hr, candidate.pk, recruitment_number="manual")
    active_person = Person.objects.create(name="已建档人员", employee_no="STAFF-NO")
    case.person = active_person
    case.save(update_fields=["person"])
    submit("recA", mode="refresh", batch=3, number="REC-NEW", number_status="ready")
    assert (
        submit("recA", mode="refresh", batch=2, number="REC-OLD", name="过期名字")["issue"]
        == "stale_observation"
    )
    candidate.refresh_from_db()
    receipt.refresh_from_db()
    assert candidate.details["name"] == "候选同名"
    assert candidate.formal_source.snapshot["recruitment_number"] == "REC-NEW"
    assert candidate.details["recruitment_number"] == "REC-FIXED"
    assert candidate.details["local_training"]["day_2"]["passed_at"] == original_pass
    assert receipt.bound_person_id == active_person.pk
    assert receipt.candidate_id == candidate.pk
    assert receipt.onboarding_id == case.pk


@pytest.mark.django_db
def test_paginated_register_and_training_are_scoped_before_person_exists(
    client, django_user_model, settings
):
    hr = user_with(
        django_user_model, "register-hr", "view_candidate", "manage_candidate_training_scope"
    )
    pm = user_with(django_user_model, "register-pm", "view_candidate", "change_candidate")
    manager = user_with(django_user_model, "register-manager", "view_candidate", "change_candidate")
    noaccess = user_with(django_user_model, "register-none")
    company = Organization.objects.create(
        organization_code="FORMAL-COMPANY", organization_name="公司", organization_type="COMPANY"
    )
    people = {}
    for actor in (pm, manager):
        person = Person.objects.create(
            name=actor.username,
            employee_no=actor.username,
            company=company,
            employment_status="EMPLOYED",
        )
        people[actor.pk] = person
        UserPersonLink.objects.create(user=actor, person=person, created_by=hr)
        LoginGrant.objects.create(
            user=actor,
            tenant_key="verified-tenant",
            employee_no=person.employee_no,
            display_name=actor.username,
        )
    customer = Customer.objects.create(customer_code="FORMAL-CUSTOMER", customer_name="客户")
    project = Project.objects.create(
        project_code="FORMAL-PROJECT",
        project_name="项目一",
        customer=customer,
        status="OPERATING",
        pm=people[pm.pk],
    )
    dept = Organization.objects.create(
        organization_code="FORMAL-DEPT",
        organization_name="职能部",
        company=company,
        parent=company,
        organization_type="DEPARTMENT",
        manager_user=manager,
    )
    mapping = {"projects": {"项目一": project.pk}, "departments": {"职能部": dept.pk}}
    submit("recPM", project="项目一", work_location="地点一", number="R-PM", scope=mapping)
    submit("recDept", department="职能部", number="R-DP", scope=mapping)
    submit("recUnscoped", number="R-UN")
    pm_candidate = CandidateSourceRecord.objects.get(record_id="recPM").candidate
    dept_candidate = CandidateSourceRecord.objects.get(record_id="recDept").candidate
    assert services.candidate_page(hr, query=CandidatePageQuery(page_size=1))["total"] == 3
    for actor, own, other in (
        (pm, pm_candidate, dept_candidate),
        (manager, dept_candidate, pm_candidate),
    ):
        assert services.candidate_page(actor, query=CandidatePageQuery())["total"] == 1
        assert services.candidate_detail(actor, own.pk)["material_intake_id"] is None
        with pytest.raises(PermissionDenied):
            services.candidate_detail(actor, other.pk)
        with pytest.raises(PermissionDenied):
            services.record_local_training_pass(actor, other.pk, day=1)
        services.record_local_training_pass(actor, own.pk, day=1)
        services.record_local_training_pass(actor, own.pk, day=2)
        with pytest.raises(PermissionDenied):
            services.assign_training_scope(
                actor, own.pk, kind="department", target_id=dept.pk, reason="越权"
            )
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "candidate-qa"

    def authenticate(actor):
        LoginGrant.objects.create(
            user=actor,
            tenant_key="verified-tenant",
            employee_no=actor.username,
            display_name=actor.username,
        )
        identity = FeishuIdentity.objects.create(
            user=actor,
            app_id="candidate-qa",
            tenant_key="verified-tenant",
            open_id=f"ou_{actor.pk}",
            employee_no=actor.username,
        )
        client.force_login(actor)
        session = client.session
        session["iam_identity_id"] = identity.pk
        session["iam_auth_version"] = actor.auth_version
        session.save()

    authenticate(hr)
    response = client.get(
        "/api/v1/hr/candidates", {"q": "R-P", "project": "项目一", "page_size": 1}
    )
    assert response.status_code == 200
    assert response.json()["items"][0]["name"] == "候选同名"
    assert response.json()["items"][0]["work_location"] == "地点一"
    assert client.get("/api/v1/hr/candidates", {"result": "pending"}).json()["total"] == 1
    authenticate(noaccess)
    assert client.get("/api/v1/hr/candidates").status_code == 403
    assert client.get(f"/api/v1/hr/candidates/{pm_candidate.pk}").status_code == 403


@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["project", "department"])
@pytest.mark.parametrize("new_scope_mapped", [False, True])
def test_changed_source_scope_suspends_scoped_writes_until_hr_reviews_current_source(
    django_user_model, kind, new_scope_mapped
):
    hr = user_with(
        django_user_model, "scope-hr", "view_candidate", "manage_candidate_training_scope"
    )
    company = Organization.objects.create(
        organization_code="SCOPE-COMPANY",
        organization_name="公司",
        organization_type="COMPANY",
    )
    customer = Customer.objects.create(customer_code="SCOPE-CUSTOMER", customer_name="客户")

    def create_owner(label):
        actor = user_with(
            django_user_model,
            f"scope-{label}",
            "view_candidate",
            "change_candidate",
            "add_pendingonboarding",
        )
        person = Person.objects.create(
            name=label, employee_no=f"EMP-{label}", company=company, employment_status="EMPLOYED"
        )
        UserPersonLink.objects.create(user=actor, person=person, created_by=hr)
        LoginGrant.objects.create(
            user=actor,
            tenant_key="verified-tenant",
            employee_no=person.employee_no,
            display_name=actor.username,
        )
        if kind == "project":
            target = Project.objects.create(
                project_code=f"scope-{label}",
                project_name=label,
                customer=customer,
                pm=person,
                status="OPERATING",
            )
        else:
            target = Organization.objects.create(
                organization_code=f"scope-{label}",
                organization_name=label,
                company=company,
                parent=company,
                organization_type="DEPARTMENT",
                manager_user=actor,
            )
        return actor, target

    old_owner, old_target = create_owner("A")
    new_owner, new_target = create_owner("B")
    mapping = {"projects": {}, "departments": {}}
    mapping[f"{kind}s"]["A"] = old_target.pk
    if new_scope_mapped:
        mapping[f"{kind}s"]["B"] = new_target.pk
    submit("recScope", scope=mapping, **{kind: "A"})
    candidate = Candidate.objects.get()
    assert services.candidate_detail(old_owner, candidate.pk)["can_edit"]
    first = services.record_local_training_pass(old_owner, candidate.pk, day=1)
    stale_review = services.candidate_detail(hr, candidate.pk)["training_scope_version"]

    # Existing formal rows may have an assignment but no proof of its source scope.
    candidate.refresh_from_db()
    candidate.details.pop("training_scope_confirmation")
    candidate.save(update_fields=["details"])
    legacy_scope = services.candidate_detail(old_owner, candidate.pk)
    assert "training_scope_unverified" in legacy_scope["source_issues"]
    assert not legacy_scope["can_edit"]
    with pytest.raises(PermissionDenied):
        services.record_local_training_pass(old_owner, candidate.pk, day=2)
    submit("recScope", mode="refresh", batch=2, scope=mapping, **{kind: "A"})
    assert services.candidate_detail(old_owner, candidate.pk)["can_edit"]

    submit("recScope", mode="refresh", batch=3, scope=mapping, **{kind: "B"})
    candidate.refresh_from_db()
    stale_scope = services.candidate_detail(old_owner, candidate.pk)
    assert getattr(candidate, f"training_{kind}_id") == old_target.pk
    assert candidate.formal_source.snapshot[kind] == "B"
    assert "training_scope_unverified" in stale_scope["source_issues"]
    assert not stale_scope["can_edit"] and not stale_scope["can_retry_training_link"]
    with pytest.raises(PermissionDenied):
        services.record_local_training_pass(old_owner, candidate.pk, day=2)
    with pytest.raises(PermissionDenied):
        services.retry_formal_training_link(old_owner, candidate.pk)
    with pytest.raises(HttpError, match="培训归属已变化"):
        services.assign_training_scope(
            hr,
            candidate.pk,
            kind=kind,
            target_id=old_target.pk,
            reason="旧页面",
            expected_version=stale_review,
        )

    current = services.candidate_detail(hr, candidate.pk)["training_scope_version"]
    services.assign_training_scope(
        hr,
        candidate.pk,
        kind=kind,
        target_id=new_target.pk,
        reason="核实了来源归属",
        expected_version=current,
    )
    submit("recScope", mode="refresh", batch=4, scope=mapping, **{kind: "B"})
    candidate.refresh_from_db()
    assert getattr(candidate, f"training_{kind}_id") == new_target.pk
    assert candidate.details["local_training"]["day_1"] == first
    assert "training_scope_unverified" not in candidate.formal_source.issues
    assert services.candidate_detail(new_owner, candidate.pk)["can_edit"]
    with pytest.raises(PermissionDenied):
        services.record_local_training_pass(old_owner, candidate.pk, day=2)
    assert services.record_local_training_pass(new_owner, candidate.pk, day=2)["passed_date"]


@pytest.mark.django_db
def test_equal_source_version_with_different_projection_waits_for_verified_change():
    now = timezone.now()
    submit("recVersion", batch=10, observed_at=now, source_modified_ms=100, work_location="地点甲")
    conflict_args = {"mode": "refresh", "source_modified_ms": 100, "work_location": "地点乙"}
    assert submit("recVersion", batch=11, **conflict_args)["issue"] == "source_version_conflict"
    assert (
        submit(
            "recVersion", batch=12, mode="refresh", source_modified_ms=100, work_location="地点甲"
        )["issue"]
        == "source_version_conflict"
    )
    source = CandidateSourceRecord.objects.get()
    assert source.last_success_at == now
    assert source.snapshot["work_location"] == "地点甲"
    assert source.read_issue == "source_version_conflict"

    newer = submit(
        "recVersion",
        batch=9,
        mode="refresh",
        observed_at=now - timedelta(minutes=1),
        source_modified_ms=101,
        work_location="地点乙",
    )
    assert newer["outcome"] == "updated"
    source.refresh_from_db()
    assert source.last_batch == 9
    assert source.source_modified_ms == 101
    assert source.snapshot["work_location"] == "地点乙"
    assert source.last_success_at == now
    assert source.read_issue == ""


def _formal_case_for_preparation(actor, monkeypatch):
    monkeypatch.setattr(
        integration_services, "active_candidate_number_scope_digest", lambda: "b" * 64
    )
    submit("recPreparation", number="REC-PREP", number_status="ready")
    candidate = CandidateSourceRecord.objects.get(record_id="recPreparation").candidate
    services.record_local_training_pass(actor, candidate.pk, day=1)
    services.record_local_training_pass(actor, candidate.pk, day=2)
    return PendingOnboarding.objects.get()


@pytest.mark.django_db
def test_formal_preparation_checks_permission_valid_options_and_current_version(
    client, settings, monkeypatch
):
    activate_granular_permissions()
    hr, operator = create_ready_actor(settings, suffix="preparation-hr")
    reviewer, observer = create_ready_actor(settings, suffix="preparation-reviewer")
    for permission in (
        "hr.view_people",
        "hr.view_onboarding_candidates",
        "hr.assess_onboarding_candidates",
        "hr.manage_onboarding_candidate_scope",
        "hr.view_onboarding_cases",
        "hr.manage_onboarding_cases",
    ):
        grant_operation(operator, permission)
    grant_operation(observer, "hr.view_onboarding_cases")
    initialize()
    case = _formal_case_for_preparation(hr, monkeypatch)
    url = f"/api/v1/hr/onboarding-cases/{case.pk}/preparation"

    def authenticate(actor):
        client.force_login(actor)
        session = client.session
        session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
        session["iam_auth_version"] = actor.auth_version
        session.save()

    authenticate(reviewer)
    observer_rows = client.get("/api/v1/hr/onboarding-samples")
    assert observer_rows.status_code == 200, observer_rows.content
    assert [item["id"] for item in observer_rows.json()] == [case.pk]
    assert observer_rows.json()[0]["can_prepare"] is False
    assert client.get(url).status_code == 403
    assert client.get(f"{url}/options", {"kind": "departments"}).status_code == 403
    grant_operation(observer, "hr.manage_onboarding_cases")
    assert client.get(url).status_code == 200
    assert client.get(f"{url}/options", {"kind": "departments"}).status_code == 200
    assert (
        client.put(
            url,
            {
                "expected_version": case.updated_at.isoformat(),
                "hiring_intent": "PENDING",
                "reason": " ",
            },
            content_type="application/json",
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/v1/hr/candidate-samples/training/scope-options", {"kind": "department"}
        ).status_code
        == 403
    )

    authenticate(hr)
    initial = client.get(url)
    assert initial.status_code == 200, initial.content
    account_list = "/api/v1/hr/onboarding-samples"
    row = client.get(account_list).json()[0]
    assert row["can_prepare"]
    assert row["material_check"]["state"] == "UNLINKED"
    assert {"personal_data", "department"} <= set(row["registration_blockers"])
    assert row["account"]["status"] == "pending"

    company = Organization.objects.create(
        organization_code="PREP-COMPANY", organization_name="测试公司", organization_type="COMPANY"
    )
    department = Organization.objects.create(
        organization_code="PREP-DEPT",
        organization_name="测试任职部门",
        company=company,
        parent=company,
    )
    other_department = Organization.objects.create(
        organization_code="PREP-OTHER",
        organization_name="其他部门",
        company=company,
        parent=company,
    )
    position = Position.objects.create(
        position_code="PREP-POS",
        position_name="测试岗位",
        company=company,
        department=department,
        validity_mode="ALWAYS_ENABLED",
    )
    expired_position = Position.objects.create(
        position_code="PREP-OLD-POS",
        position_name="停用岗位",
        company=company,
        department=department,
        validity_mode="ALWAYS_DISABLED",
    )
    manager = Person.objects.create(
        name="测试经理",
        company=company,
        employee_no="PREP-MGR",
        person_type="INTERNAL",
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    location = WorkLocation.objects.create(
        code="PREP-LOCATION",
        name="测试地点",
        status=WorkLocation.Status.IN_USE,
        validity_mode=WorkLocation.Mode.ALWAYS_ENABLED,
        creation_key=uuid4(),
        created_by=hr,
    )
    disabled = WorkLocation.objects.create(
        code="PREP-PAUSED",
        name="停用地点",
        status=WorkLocation.Status.IN_USE,
        validity_mode=WorkLocation.Mode.ALWAYS_DISABLED,
        creation_key=uuid4(),
        created_by=hr,
    )
    choices = client.get(f"{url}/options", {"kind": "positions", "department_id": department.pk})
    assert choices.status_code == 200
    assert choices.json() == [{"id": position.pk, "label": position.position_name}]

    changes = {
        "expected_version": initial.json()["version"],
        "hiring_intent": "CONFIRMED",
        "department_id": department.pk,
        "position_id": position.pk,
        "work_location_id": location.pk,
        "manager_id": manager.pk,
        "reason": "已核实任职信息",
    }

    def save(**overrides):
        return client.put(url, {**changes, **overrides}, content_type="application/json")

    assert save(department_id=other_department.pk).status_code == 422
    assert save(position_id=expired_position.pk).status_code == 422
    assert save(work_location_id=disabled.pk).status_code == 422
    assert save(reason=" ").status_code == 422
    assert (
        client.post(
            f"{account_list}/{case.pk}/simulate",
            {"stage": "confirm_hiring"},
            content_type="application/json",
        ).status_code
        == 409
    )
    count_people = Person.objects.count()
    saved = save()
    assert saved.status_code == 200, saved.content
    current = saved.json()
    assert current["hiring_intent"] == "CONFIRMED"
    assert current["position"]["id"] == position.pk
    assert current["work_location"]["id"] == location.pk
    assert client.get(url).json() == current
    row = client.get(account_list).json()[0]
    assert row["hiring_confirmed"]
    assert row["department"] == department.organization_name
    assert row["role"] == position.position_name
    assert row["work_location"] == location.name
    assert row["material_check"]["state"] == "UNLINKED"
    assert "department" not in row["registration_blockers"]
    assert "account_activation" in row["registration_blockers"]

    assert save(hiring_intent="DECLINED").status_code == 409
    assert save(expected_version=current["version"]).json() == current
    assert BusinessOperation.objects.filter(action="onboarding.preparation_saved").count() == 1
    corrected = save(
        expected_version=current["version"], hiring_intent="DECLINED", reason="意愿更正"
    )
    assert corrected.status_code == 200, corrected.content
    assert client.get(account_list).json()[0]["hiring_intent"] == "DECLINED"
    audit = BusinessOperation.objects.get(action="onboarding.preparation_saved", reason="意愿更正")
    assert audit.before["hiring_intent"] == "CONFIRMED"
    assert audit.after["hiring_intent"] == "DECLINED"
    assert audit.actor_id == hr.pk
    case.refresh_from_db()
    assert case.person_id is None
    assert case.status == "ACTIVE"
    assert case.details["local_account"] == {"status": "pending"}
    assert "local_exit" not in case.details
    assert Person.objects.count() == count_people

    location.validity_mode = WorkLocation.Mode.ALWAYS_DISABLED
    location.save(update_fields=["validity_mode"])
    reopened = client.get(url).json()
    assert reopened["work_location"] is None
    assert reopened["fields_to_review"] == ["工作地点"]
    assert save(expected_version=corrected.json()["version"]).status_code == 422

    case.person = manager
    case.save(update_fields=["person", "updated_at"])
    assert client.get(url).status_code == 409
    assert save(expected_version=case.updated_at.isoformat()).status_code == 409


@pytest.mark.django_db(transaction=True)
def test_formal_preparation_concurrent_edits_have_one_winner(django_user_model, monkeypatch):
    assert connection.vendor == "postgresql"
    initialize()
    hr = user_with(
        django_user_model,
        "preparation-race-hr",
        "view_candidate",
        "change_candidate",
        "view_pendingonboarding",
        "change_pendingonboarding",
        "manage_candidate_training_scope",
    )
    case = _formal_case_for_preparation(hr, monkeypatch)
    gate = Barrier(2)

    def save_intent(intent):
        close_old_connections()
        try:
            actor = django_user_model.objects.get(pk=hr.pk)
            gate.wait(timeout=10)
            payload = OnboardingPreparationInput(
                expected_version=case.updated_at, hiring_intent=intent, reason="并发核验"
            )
            outcome = services.save_onboarding_preparation(actor, case.pk, payload)
            assert outcome["hiring_intent"] == intent
            return 200
        except HttpError as error:
            return error.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save_intent, ("CONFIRMED", "DECLINED")))
    assert sorted(results) == [200, 409]
    assert BusinessOperation.objects.filter(action="onboarding.preparation_saved").count() == 1


@pytest.mark.django_db
def test_candidate_page_filters_by_arrival_date_range(django_user_model):
    initialize()
    hr = user_with(
        django_user_model,
        "arrival-filter-hr",
        "view_candidate",
        "change_candidate",
        "manage_candidate_training_scope",
    )
    for rid, name, arrival in (
        ("rec-arrival-1201", "到岗早", "2026-12-01"),
        ("rec-arrival-1203", "到岗中", "2026-12-03"),
        ("rec-arrival-1206", "到岗晚", "2026-12-06"),
        ("rec-arrival-invalid", "到岗异常", "待定"),
        ("rec-arrival-empty", "无到岗", None),
    ):
        submit(rid, name=name)
        cand = CandidateSourceRecord.objects.get(record_id=rid).candidate
        assert cand is not None
        if arrival is None:
            cand.details.pop("arrival_date", None)
        else:
            cand.details["arrival_date"] = arrival
        cand.save(update_fields=["details"])
    in_range_id = CandidateSourceRecord.objects.get(record_id="rec-arrival-1203").candidate_id

    page = services.candidate_page(
        hr,
        query=CandidatePageQuery(
            arrival_from=date(2026, 12, 2),
            arrival_to=date(2026, 12, 5),
        ),
    )
    assert [row["id"] for row in page["items"]] == [in_range_id]
    assert page["items"][0]["arrival_date"] == "2026-12-03"

    with pytest.raises(HttpError, match="到岗日期起点不能晚于终点"):
        services.candidate_page(
            hr,
            query=CandidatePageQuery(
                arrival_from=date(2026, 12, 5),
                arrival_to=date(2026, 12, 2),
            ),
        )


def test_candidate_page_filters_all_six_first_day_states(django_user_model):
    initialize()
    hr = user_with(
        django_user_model,
        "first-day-filter-hr",
        "view_candidate",
        "change_candidate",
        "manage_candidate_training_scope",
    )
    created = {}
    for rid, name, status in (
        ("rec-fd-pending", "待定甲", "待确定"),
        ("rec-fd-empty", "空态乙", None),
        ("rec-fd-training", "在培丙", "培训中"),
        ("rec-fd-pre", "岗前放弃丁", "岗前培训中放弃"),
        ("rec-fd-lost", "失联戊", "放弃到岗-未签到/失联"),
        ("rec-fd-other", "其他放弃己", "放弃到岗-个人原因"),
        ("rec-fd-passed", "通过庚", "通过"),
        ("rec-fd-elim", "淘汰辛", "淘汰"),
    ):
        submit(rid, name=name)
        cand = CandidateSourceRecord.objects.get(record_id=rid).candidate
        assert cand is not None
        cand.details["training_flow"] = "project_v1"
        if status is None:
            cand.details.pop("first_day_status", None)
        else:
            cand.details["first_day_status"] = status
        cand.save(update_fields=["details"])
        created[rid] = cand.pk

    def ids(key):
        return {
            row["id"]
            for row in services.candidate_page(hr, query=CandidatePageQuery(first_day=key))["items"]
        }

    assert ids("pending") == {created["rec-fd-pending"], created["rec-fd-empty"]}
    assert ids("training") == {created["rec-fd-training"]}
    assert ids("pre_abandoned") == {created["rec-fd-pre"]}
    assert ids("abandoned") == {created["rec-fd-lost"], created["rec-fd-other"]}
    assert ids("passed") == {created["rec-fd-passed"]}
    assert ids("eliminated") == {created["rec-fd-elim"]}
