import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from modules.annotation import services
from modules.annotation.models import (
    PersonnelArrangement,
    PersonnelOutputCase,
    PersonnelOutputObservation,
    PersonnelScheduleEvidence,
)

from .test_personnel_transfers import TODAY
from .test_personnel_transfers import roster as roster

pytestmark = pytest.mark.django_db


def test_roster_has_one_permission_evaluation(roster):
    with CaptureQueriesContext(connection) as queries:
        page = services.scheduling_rows(roster.original, view="roster")
    assert any(row["person_id"] == roster.worker.pk for row in page["items"])
    assert len(queries) < 65, len(queries)


def test_changes_to_own_grants_take_effect_on_next_read(roster):
    from tests.granular_helpers import grant_operation

    f = roster
    first = services.scheduling_workspace(f.original)
    first_actions = next(p["actions"] for p in first["projects"] if p["id"] == f.source.pk)
    assert "release" in first_actions and "request" in first_actions
    grant_operation(
        f.original_person, "annotation.release_personnel_schedule", "self", effect="deny"
    )
    second = services.scheduling_workspace(f.original)
    actions = next(p["actions"] for p in second["projects"] if p["id"] == f.source.pk)
    assert "release" not in actions and "request" in actions


def test_case_details_only_enriched_for_selected_page(roster):
    for index in range(5):
        source = f"review-page-{index}"
        evidence = PersonnelScheduleEvidence.objects.create(
            source_system="test",
            source_key=source,
            source_version="1",
            snapshot={"attendance_hours": "8"},
            verified=True,
        )
        row = PersonnelOutputObservation.objects.create(
            evidence=evidence,
            project=roster.source,
            person_id=roster.worker.pk,
            source_key=source,
            work_date=TODAY,
            reason="SOURCE_UNVERIFIED",
        )
        case = PersonnelOutputCase.objects.create(
            project=roster.source,
            person_id=roster.worker.pk,
            starts_on=TODAY,
            ends_on=TODAY,
            reason="SOURCE_UNVERIFIED",
        )
        case.observations.add(row)
    with CaptureQueriesContext(connection) as queries:
        page = services.scheduling_rows(
            roster.original, view="cases", project_id=roster.source.pk, offset=4, limit=1
        )
    assert page["total"] == 5
    assert [item["case_id"] for item in page["items"]] == [case.pk]
    assert page["items"][0]["details"][0]["evidence_id"] == evidence.pk
    assert sum("'personnel_output_review'" in q["sql"] for q in queries) == 1


def test_requests_view_handles_arrangement_without_request_item_id(roster):
    from modules.annotation.use_cases.personnel_todos import personnel_schedule_todos

    plan = PersonnelArrangement.objects.create(
        person=roster.worker,
        project=roster.target,
        manager=roster.receiver_person,
        actor=roster.receiver,
        kind="TRANSFER",
        status="PENDING",
        starts_on=TODAY,
        version=1,
        source={
            "original_project_id": roster.source.pk,
            "original_pm_id": roster.original_person.pk,
        },
    )
    todos = personnel_schedule_todos(roster.original, category="requests")
    matched = [item for item in todos if item.get("arrangement_id") == plan.pk]
    assert len(matched) == 1
    assert matched[0]["created_at"] is not None

    page = services.scheduling_rows(roster.original, view="requests")
    assert any(item["arrangement_id"] == plan.pk for item in page["items"])


def test_rests_view_handles_string_and_boolean_source_payloads(roster):
    str_leave = PersonnelArrangement.objects.create(
        person=roster.worker,
        project=roster.source,
        manager=roster.original_person,
        actor=roster.original,
        kind="LEAVE",
        status="ACTIVE",
        starts_on=TODAY,
        version=1,
        source="legacy-string-source",
    )
    json_leave = PersonnelArrangement.objects.create(
        person=roster.worker,
        project=roster.source,
        manager=roster.original_person,
        actor=roster.original,
        kind="LEAVE",
        status="CONFIRMED",
        starts_on=TODAY,
        version=1,
        source='{"confirmed_at": "2026-12-01T10:00:00+08:00", "output_correction": true}',
    )
    page = services.scheduling_rows(roster.original, view="rests")
    by_id = {item["arrangement_id"]: item for item in page["items"]}
    assert str_leave.pk in by_id
    assert by_id[str_leave.pk]["decided_at"] == ""
    assert json_leave.pk in by_id
    assert by_id[json_leave.pk]["decided_at"] == "2026-12-01T10:00:00+08:00"


def _bind_verified_intake(person, issuer, *, seq: int, materials: dict, education_overrides=None):
    from django.utils import timezone

    from modules.hr.models import (
        Candidate,
        CandidateNumberReservation,
        OnboardingMaterialIntake,
        OnboardingMaterialReceipt,
        PendingOnboarding,
    )
    from modules.hr.use_cases.onboarding_registration_receipts import RECEIPT

    source_key = f"sched-cand-{seq}"
    rec_no = f"R-SCHED-{seq}"
    candidate = Candidate.objects.create(source_key=source_key, details={"name": person.name})
    CandidateNumberReservation.objects.create(
        employee_no=person.employee_no,
        sequence=seq,
        source_key=source_key,
        person=person,
    )
    onboarding = PendingOnboarding.objects.create(
        person=person,
        status="ACTIVE",
        details={
            "employee_no": person.employee_no,
            "recruitment_number": rec_no,
            "formal_candidate_source": source_key,
        },
    )
    receipt = OnboardingMaterialReceipt.objects.create(
        candidate=candidate,
        onboarding=onboarding,
        bound_person=person,
        recruitment_number=rec_no,
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
        match_issue="",
        source_submission_key="placeholder",
    )
    intake = OnboardingMaterialIntake.objects.create(
        receipt=receipt,
        candidate=candidate,
        issued_by=issuer,
        recruitment_number=rec_no,
        submitted_at=timezone.now(),
        materials=materials,
        education_overrides=education_overrides or {},
    )
    receipt.source_submission_key = f"public-form:{intake.pk}"
    receipt.save(update_fields=["source_submission_key"])
    onboarding.details[RECEIPT] = {
        "state": "registered",
        "receipt_id": receipt.pk,
        "person_id": person.pk,
    }
    onboarding.save(update_fields=["details"])
    return intake


def test_roster_and_pools_expose_sanitized_backgrounds_and_filter_intersection(roster):
    import json
    from datetime import timedelta

    from django.test import Client
    from django.utils import timezone

    from modules.annotation.models import PersonnelManagementPeriod, ProjectMember
    from modules.hr.models import Person
    from modules.iam.models import FeishuIdentity
    from modules.integration.models import FeishuPersonnelSourceSnapshot

    roster.worker.employment_type = "FULL_TIME"
    roster.worker.save(update_fields=["employment_type"])
    _bind_verified_intake(
        roster.worker,
        roster.original,
        seq=81001,
        materials={
            "name": roster.worker.name,
            "gender": "女",
            "phone": "13800138999",
            "address": "重庆市保密住址101号",
            "identity_number": "500101199801019876",
            "bank_account": "6225880199998888",
            "education": "本科",
            "major": "软件工程",
        },
        education_overrides={"education": "硕士研究生"},
    )
    FeishuPersonnelSourceSnapshot.objects.create(
        person=roster.worker,
        source="FEISHU_PERSONNEL_MASTER",
        state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
        source_record_id="rec-worker-1",
        employee_no_snapshot=roster.worker.employee_no,
        last_success_at=timezone.now(),
        snapshot={
            "学历": "大专",  # 已核验本地入职资料/覆盖值优先于飞书快照
            "专业": "旧飞书专业",
            "能力标签": ["双语评测", "代码质检"],
            "联系电话": "13800138999",
            "身份证号": "500101199801019876",
            "薪资": "32000",
        },
    )

    worker_b = Person.objects.create(
        employee_no="WORKER-2",
        name="全职乙",
        employment_type="FULL_TIME",
        employment_status="EMPLOYED",
        manager=roster.original_person,
    )
    worker_unverified = Person.objects.create(
        employee_no="WORKER-3",
        name="快照未核验丙",
        employment_type="FULL_TIME",
        employment_status="EMPLOYED",
        manager=roster.original_person,
    )
    for idx, person in enumerate((worker_b, worker_unverified), start=2):
        ev = PersonnelScheduleEvidence.objects.create(
            source_system="roster",
            source_key=f"worker-bg-{idx}",
            source_version="2026",
            verified=True,
        )
        PersonnelManagementPeriod.objects.create(
            person=person,
            manager=roster.original_person,
            starts_on=TODAY - timedelta(days=20),
            classification="FULL_TIME",
            evidence=ev,
            confirmed_by=roster.original,
        )
        ProjectMember.objects.create(
            project=roster.source,
            member_type="INTERNAL",
            person=person,
            project_role="ANNOTATOR",
            work_type="OFFICIAL",
            status="ACTIVE",
            joined_at=timezone.now() - timedelta(days=5),
            name_snapshot=person.name,
        )
        PersonnelArrangement.objects.create(
            project=roster.source,
            person=person,
            actor=roster.original,
            manager=roster.original_person,
            kind="RELEASE",
            status="PUBLISHED",
            starts_on=TODAY,
            version=1,
        )

    FeishuPersonnelSourceSnapshot.objects.create(
        person=worker_b,
        source="FEISHU_PERSONNEL_MASTER",
        state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
        source_record_id="rec-worker-2",
        employee_no_snapshot=worker_b.employee_no,
        last_success_at=timezone.now(),
        snapshot={
            "学历": "本科",
            "专业": "英语语言文学",
            "能力标签": "多语种翻译，C/C++；双语评测",
        },
    )
    # 工号快照不一致的记录不得作为权威来源透出
    FeishuPersonnelSourceSnapshot.objects.create(
        person=worker_unverified,
        source="FEISHU_PERSONNEL_MASTER",
        state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
        source_record_id="rec-worker-3",
        employee_no_snapshot="STALE-EMP-NO",
        last_success_at=timezone.now(),
        snapshot={
            "学历": "博士研究生",
            "专业": "机密专业",
            "能力标签": ["机密标签"],
        },
    )

    page = services.scheduling_rows(
        roster.original, view="roster", project_id=roster.source.pk, limit=50
    )
    by_person = {item["person_id"]: item for item in page["items"]}
    assert by_person[roster.worker.pk]["education"] == "硕士研究生"
    assert by_person[roster.worker.pk]["major"] == "软件工程"
    assert by_person[roster.worker.pk]["ability_tags"] == ["双语评测", "代码质检"]

    assert by_person[worker_b.pk]["education"] == "本科"
    assert by_person[worker_b.pk]["major"] == "英语语言文学"
    assert by_person[worker_b.pk]["ability_tags"] == ["多语种翻译", "C/C++", "双语评测"]

    assert by_person[worker_unverified.pk]["education"] is None
    assert by_person[worker_unverified.pk]["major"] is None
    assert by_person[worker_unverified.pk]["ability_tags"] == []

    serialized = json.dumps(page, ensure_ascii=False, default=str)
    for secret in (
        "13800138999",
        "保密住址",
        "500101199801019876",
        "6225880199998888",
        "32000",
        "机密专业",
        "机密标签",
    ):
        assert secret not in serialized

    assert set(page["ability_tag_options"]) >= {"双语评测", "代码质检", "多语种翻译", "C/C++"}
    assert "硕士研究生" in page["education_options"] and "本科" in page["education_options"]

    # 能力标签任一匹配（OR）
    any_tag = services.scheduling_rows(
        roster.original,
        view="roster",
        project_id=roster.source.pk,
        ability_tags=["代码质检", "C/C++"],
    )
    assert {r["person_id"] for r in any_tag["items"]} == {roster.worker.pk, worker_b.pk}

    # 多字段交集（AND），且筛选项列表仍保留完整范围的候选标签
    intersected = services.scheduling_rows(
        roster.original,
        view="roster",
        project_id=roster.source.pk,
        ability_tags=["双语评测"],
        educations=["硕士研究生"],
        major="软件",
    )
    assert [r["person_id"] for r in intersected["items"]] == [roster.worker.pk]
    assert set(intersected["ability_tag_options"]) >= {
        "双语评测",
        "代码质检",
        "多语种翻译",
        "C/C++",
    }

    # HTTP 路由多值查询参数与可用人员池（fulltime）筛选验证
    client = Client()
    client.force_login(roster.original)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=roster.original).pk
    session["iam_auth_version"] = roster.original.auth_version
    session.save()

    resp = client.get(
        "/api/v1/annotation-projects/scheduling/rows",
        {
            "view": "fulltime",
            "project_ids": [roster.source.pk],
            "statuses": ["PUBLISHED"],
            "manager_ids": [roster.original_person.pk],
            "ability_tags": ["C/C++", "不存在标签"],
            "educations": ["本科", "硕士研究生"],
            "majors": ["英语", "不存在专业"],
            "availabilities": ["now", "future"],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert [r["person_id"] for r in body["items"]] == [worker_b.pk]
    assert body["items"][0]["ability_tags"] == ["多语种翻译", "C/C++", "双语评测"]
    assert {opt["id"] for opt in body["project_options"]} >= {roster.source.pk}
    assert set(body["major_options"]) >= {"英语语言文学"}

    # 在项人员多选参数组合查询与越权隔离
    roster_multi = client.get(
        "/api/v1/annotation-projects/scheduling/rows",
        {
            "view": "roster",
            "project_ids": [roster.source.pk, roster.extra.pk],
            "statuses": ["PUBLISHED", "UNPUBLISHED"],
            "classifications": ["FULL_TIME", "INTERN"],
            "relations": ["OWN", "BORROWED"],
            "majors": ["软件", "英语"],
        },
    )
    assert roster_multi.status_code == 200
    roster_body = roster_multi.json()
    assert {r["person_id"] for r in roster_body["items"]} == {roster.worker.pk, worker_b.pk}
    assert set(roster_body["major_options"]) >= {"软件工程", "英语语言文学"}

    outside_multi = client.get(
        "/api/v1/annotation-projects/scheduling/rows",
        {
            "view": "roster",
            "project_ids": [roster.target.pk],
        },
    )
    assert outside_multi.status_code == 200
    assert outside_multi.json()["items"] == []
