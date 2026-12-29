import hashlib
import json
from datetime import date, datetime
from uuid import uuid4

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import Client
from django.utils import timezone
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.annotation import models
from modules.hr.models import (
    Candidate,
    CandidateNumberReservation,
    OnboardingMaterialIntake,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    Person,
    PersonMonthlyCostLabel,
)
from modules.hr.use_cases.monthly_cost_labels import current_label_month
from modules.hr.use_cases.onboarding_registration_receipts import RECEIPT
from modules.iam.models import FeishuIdentity
from modules.integration import services as integration_services
from modules.integration.models import FeishuPersonnelSourceSnapshot, PersonnelAttachmentArchive
from modules.organization.models import Organization, Position, WorkLocation


@pytest.mark.parametrize(
    "arrival", [datetime(2026, 11, 30, 18), " 2026-11-30T18:00:00 "], ids=["datetime", "spaces"]
)
def test_training_candidate_arrival_is_a_calendar_date(arrival):
    from modules.annotation.use_cases.project_personnel import _training_candidate_row

    candidate = Candidate(details={"arrival_date": arrival})
    row = _training_candidate_row(candidate, project_is_current=True)
    assert row["first_work_date"] == date(2026, 11, 30)


def _login_client(actor) -> Client:
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return client


def _create_member_with_pii_sources(project, manager, actor):
    company = Organization.objects.create(
        organization_code="COMP-PROF",
        organization_name="测试法人公司",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    dept = Organization.objects.create(
        organization_code="DEPT-PROF",
        organization_name="多模态交付部",
        organization_type="DEPARTMENT",
        parent=company,
        status="ACTIVE",
    )
    position = Position.objects.create(
        position_code="POS-QA-LEAD",
        position_name="高级质检组长",
        organization=dept,
        status="ACTIVE",
    )
    location = WorkLocation.objects.create(
        code="LOC-CQ",
        name="重庆渝北基地",
        status="IN_USE",
        validity_mode="ALWAYS_ENABLED",
        creation_key=uuid4(),
        created_by=actor,
    )
    member = Person.objects.create(
        employee_no="MCE00090001",
        name="张项目成员",
        company=company,
        organization=dept,
        position=position,
        work_location_ref=location,
        manager=manager,
        employment_type="FULL_TIME",
        employment_status=Person.EmploymentStatus.EMPLOYED,
        probation_status=Person.ProbationStatus.REGULAR,
        job_level="P5",
        hire_date=date(2025, 3, 1),
        special_plans=["晨星计划第三期"],
        work_experience_summary="3年多模态评测与质检经验",
    )
    month = current_label_month()
    PersonMonthlyCostLabel.objects.create(
        person=member,
        month=month,
        delivery_line="通用评测交付线",
        manual_label="L3",
        version=1,
    )
    models.ProjectMember.objects.create(
        project=project,
        person=member,
        member_type="INTERNAL",
        status="ACTIVE",
        joined_at=timezone.now(),
        project_role="QA",
        work_type="质检",
        name_snapshot=member.name,
    )

    candidate = Candidate.objects.create(
        source_key="formal-cand-90001",
        training_project=project,
        details={"name": member.name},
    )
    CandidateNumberReservation.objects.create(
        employee_no=member.employee_no,
        sequence=90001,
        source_key=candidate.source_key,
        person=member,
    )
    onboarding = PendingOnboarding.objects.create(
        person=member,
        status="ACTIVE",
        details={
            "employee_no": member.employee_no,
            "recruitment_number": "R-90001",
            "formal_candidate_source": candidate.source_key,
            "direct_contract_status": "signed",
        },
    )
    receipt = OnboardingMaterialReceipt.objects.create(
        candidate=candidate,
        onboarding=onboarding,
        bound_person=member,
        recruitment_number="R-90001",
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
        match_issue="",
        source_submission_key="placeholder",
    )
    intake = OnboardingMaterialIntake.objects.create(
        receipt=receipt,
        candidate=candidate,
        issued_by=actor,
        recruitment_number="R-90001",
        submitted_at=timezone.now(),
        materials={
            "name": member.name,
            "gender": "女",
            "phone": "13800138000",
            "address": "重庆市渝北区保密家庭住址99号",
            "emergency_name": "张紧急亲属",
            "emergency_relationship": "母亲",
            "emergency_phone": "13900139000",
            "ethnicity": "汉族",
            "political_status": "共青团员",
            "native_place": "重庆市",
            "has_previous_name": True,
            "previous_name": "张曾用名",
            "identity_type": "中国大陆居民",
            "identity_number": "500101199901011234",
            "entered_on": "2024-01-01",
            "leaves_on": "2028-01-01",
            "education": "本科",
            "school": "重庆大学",
            "major": "软件工程",
            "graduation": "2024年6月",
            "english": "CET6",
            "bank": "招商银行",
            "bank_account": "6225880123456789",
            "bank_branch": "招商银行重庆分行",
        },
        attachment_paths={
            "identity_file": "hr/onboarding-materials/1/a" + "0" * 31 + ".pdf",
            "education_file": "hr/onboarding-materials/1/b" + "0" * 31 + ".pdf",
            "bank_file": "hr/onboarding-materials/1/c" + "0" * 31 + ".pdf",
        },
    )
    receipt.source_submission_key = f"public-form:{intake.pk}"
    receipt.save(update_fields=["source_submission_key"])
    onboarding.details[RECEIPT] = {
        "state": "registered",
        "receipt_id": receipt.pk,
        "person_id": member.pk,
    }
    onboarding.save(update_fields=["details"])

    FeishuPersonnelSourceSnapshot.objects.create(
        person=member,
        source="FEISHU_PERSONNEL_MASTER",
        state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
        source_record_id="rec-90001",
        employee_no_snapshot=member.employee_no,
        last_success_at=timezone.now(),
        snapshot={
            "性别": "男",  # 已核验入职资料应优先于飞书快照
            "学校": "旧飞书学校",
            "邮箱": "zhang.member@muchen.test",
            "工作号": "fs-work-90001",
            "飞书账号": "fs-work-90001",
            "个人飞书帐号": "personal-feishu-secret",
            "联系电话": "13800138000",
            "联系地址": "飞书保密地址88号",
            "紧急联系人": "张紧急亲属",
            "紧急联系人电话号码": "13900139000",
            "身份证号": "500101199901011234",
            "生日": "1999-01-01",
            "民族": "汉族",
            "政治面貌": "正式党员",
            "籍贯": "四川成都",
            "曾用名": "张曾用名",
            "薪资": "25000",
            "招商银行卡号": "6225880123456789",
            "院校等级": "985",
            "专业类型": "理工",
            "能力标签": ["双语评测", "代码质检"],
            "简历补充": "熟悉大模型 RLHF 标注与质检规范",
            "学信网报告（在校生）/毕业证、学位证（毕业生）": [
                {"name": "xuexinwang.pdf", "file_token": "tok-edu-secret"}
            ],
            "身份证正反面pdf文件": [{"name": "idcard.pdf", "file_token": "tok-id-secret"}],
        },
    )
    return member, month


@pytest.mark.django_db
def test_pm_without_hr_permissions_reads_sanitized_project_personnel_profile(output_fixture):
    f = output_fixture
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_project", "self")
    f.project.is_legacy = False
    f.project.project_origin = "HISTORICAL_IMPORT"
    f.project.save(update_fields=["is_legacy", "project_origin"])

    member, month = _create_member_with_pii_sources(f.project, f.person, f.actor)
    client = _login_client(f.actor)

    # 确认普通 PM 没有任何 HR 档案查看权
    assert client.get(f"/api/v1/hr/people/{member.pk}").status_code == 403

    response = client.get(
        f"/api/v1/annotation-projects/projects/{f.project.pk}/personnel/person:{member.pk}/profile"
    )
    assert response.status_code == 200
    assert response["Cache-Control"] == "private, no-store"
    body = response.json()

    assert body["has_master_profile"] is True
    assert body["employee_no"] == "MCE00090001"
    assert body["employment_status"] == "EMPLOYED"
    assert body["department_name"] == "多模态交付部"
    assert body["position_name"] == "高级质检组长"
    assert body["work_location_name"] == "重庆渝北基地"
    assert body["manager_name"] == f.person.name
    assert body["gender"] == "女"
    assert body["work_email"] == "zhang.member@muchen.test"
    assert body["company_feishu_account"] == "fs-work-90001"
    assert body["company_feishu_account_conflict"] is False
    assert body["employment_type"] == "FULL_TIME"
    assert body["personnel_stage"] == "REGULAR"
    assert body["job_level"] == "P5"
    assert body["hire_date"] == "2025-03-01"
    assert isinstance(body["on_duty_days"], int) and body["on_duty_days"] > 0
    assert body["special_plans"] == ["晨星计划第三期"]
    assert body["monthly_cost_label"] == {
        "month": month.isoformat(),
        "label": "L3",
        "pending": False,
    }
    assert body["roles"] == ["QA"]
    assert body["work_types"] == ["质检"]
    assert body["background"] == {
        "education": "本科",
        "institution_tier": "985",
        "school": "重庆大学",
        "major": "软件工程",
        "major_type": "理工",
        "graduation": "2024年6月",
        "english": "CET6",
        "ability_tags": "双语评测、代码质检",
        "work_experience_summary": "3年多模态评测与质检经验",
        "resume_supplement": "熟悉大模型 RLHF 标注与质检规范",
        "education_attachments": [],
    }

    serialized = json.dumps(body, ensure_ascii=False)
    for forbidden in (
        "13800138000",
        "13900139000",
        "保密家庭住址",
        "飞书保密地址",
        "张紧急亲属",
        "500101199901011234",
        "6225880123456789",
        "张曾用名",
        "汉族",
        "共青团员",
        "正式党员",
        "1999-01-01",
        "四川成都",
        "personal-feishu-secret",
        "25000",
        "xuexinwang.pdf",
        "tok-edu-secret",
        "idcard.pdf",
        "education_file",
        "identity_file",
        "bank_file",
        "测试法人公司",
    ):
        assert forbidden not in serialized


@pytest.mark.django_db
def test_pm_without_hr_permissions_can_view_and_download_only_education_attachments(
    output_fixture, settings, tmp_path
):
    f = output_fixture
    settings.MEDIA_ROOT = tmp_path
    settings.FEISHU_PERSONNEL_SOURCE = {
        "tenant_key": "tenant-edu-test",
        "fields": {
            "学信网报告（在校生）/毕业证、学位证（毕业生）": "fldEdu01",
            "身份证正反面pdf文件": "fldId01",
        },
    }
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_project", "self")
    f.project.is_legacy = False
    f.project.project_origin = "HISTORICAL_IMPORT"
    f.project.save(update_fields=["is_legacy", "project_origin"])

    member, _ = _create_member_with_pii_sources(f.project, f.person, f.actor)
    intake = OnboardingMaterialIntake.objects.get(recruitment_number="R-90001")
    edu_bytes = b"%PDF-1.4 intake-education-proof"
    id_bytes = b"%PDF-1.4 secret-id-card"
    bank_bytes = b"%PDF-1.4 secret-bank-card"
    intake_edu_path = f"hr/onboarding-materials/{intake.pk}/{'b' * 32}.pdf"
    intake_id_path = f"hr/onboarding-materials/{intake.pk}/{'a' * 32}.pdf"
    intake_bank_path = f"hr/onboarding-materials/{intake.pk}/{'c' * 32}.pdf"
    default_storage.save(intake_edu_path, ContentFile(edu_bytes))
    default_storage.save(intake_id_path, ContentFile(id_bytes))
    default_storage.save(intake_bank_path, ContentFile(bank_bytes))
    intake.attachment_paths = {
        "education_file": intake_edu_path,
        "identity_file": intake_id_path,
        "bank_file": intake_bank_path,
    }
    intake.save(update_fields=["attachment_paths"])

    archive_edu_bytes = b"%PDF-1.4 feishu-xuexinwang-report"
    archive_edu_path = f"integration/personnel-archives/{member.pk}/edu.pdf"
    default_storage.save(archive_edu_path, ContentFile(archive_edu_bytes))
    edu_version_key = "d" * 64
    PersonnelAttachmentArchive.objects.create(
        person=member,
        employee_no=member.employee_no,
        tenant_key="tenant-edu-test",
        source_digest="1" * 64,
        source_record_id="rec-90001",
        field_name="学信网报告（在校生）/毕业证、学位证（毕业生）",
        field_id="fldEdu01",
        version_key=edu_version_key,
        fingerprint="e" * 64,
        name="学信网认证报告.pdf",
        observed_at=timezone.now(),
        state=PersonnelAttachmentArchive.State.ARCHIVED,
        storage_path=archive_edu_path,
        content_digest=hashlib.sha256(archive_edu_bytes).hexdigest(),
    )

    archive_id_bytes = b"%PDF-1.4 feishu-secret-idcard"
    archive_id_path = f"integration/personnel-archives/{member.pk}/id.pdf"
    default_storage.save(archive_id_path, ContentFile(archive_id_bytes))
    id_version_key = "f" * 64
    PersonnelAttachmentArchive.objects.create(
        person=member,
        employee_no=member.employee_no,
        tenant_key="tenant-edu-test",
        source_digest="1" * 64,
        source_record_id="rec-90001",
        field_name="身份证正反面pdf文件",
        field_id="fldId01",
        version_key=id_version_key,
        fingerprint="9" * 64,
        name="身份证正反面.pdf",
        observed_at=timezone.now(),
        state=PersonnelAttachmentArchive.State.ARCHIVED,
        storage_path=archive_id_path,
        content_digest=hashlib.sha256(archive_id_bytes).hexdigest(),
    )

    client = _login_client(f.actor)
    # 确认普通 PM 仍无权访问 HR 人员详情或 HR 附件接口
    assert client.get(f"/api/v1/hr/people/{member.pk}").status_code == 403
    assert (
        client.get(
            f"/api/v1/hr/onboarding-materials/{intake.pk}/attachments/education_file/"
        ).status_code
        == 403
    )

    profile_resp = client.get(
        f"/api/v1/annotation-projects/projects/{f.project.pk}/personnel/person:{member.pk}/profile"
    )
    assert profile_resp.status_code == 200
    attachments = profile_resp.json()["background"]["education_attachments"]
    assert [item["name"] for item in attachments] == ["学历证明附件.pdf", "学信网认证报告.pdf"]
    assert all(
        item["download_url"].startswith(
            f"/api/v1/annotation-projects/projects/{f.project.pk}/personnel/person:{member.pk}/education-attachments/"
        )
        for item in attachments
    )
    assert "身份证正反面.pdf" not in json.dumps(profile_resp.json(), ensure_ascii=False)

    # 两个学历证明附件均可直接下载且响应头安全
    intake_dl = client.get(attachments[0]["download_url"])
    assert intake_dl.status_code == 200
    assert intake_dl["Cache-Control"] == "private, no-store"
    assert intake_dl["X-Content-Type-Options"] == "nosniff"
    assert "attachment" in intake_dl["Content-Disposition"]
    assert b"".join(intake_dl.streaming_content) == edu_bytes

    archive_dl = client.get(attachments[1]["download_url"])
    assert archive_dl.status_code == 200
    assert archive_dl["Cache-Control"] == "private, no-store"
    assert archive_dl["X-Content-Type-Options"] == "nosniff"
    assert "attachment" in archive_dl["Content-Disposition"]
    assert b"".join(archive_dl.streaming_content) == archive_edu_bytes

    # 任何非学历附件（证件/银行卡/身份证归档）即使猜出 key 也一律 404
    base_url = (
        f"/api/v1/annotation-projects/projects/{f.project.pk}/personnel/"
        f"person:{member.pk}/education-attachments"
    )
    for blocked_key in (
        "identity_file",
        "bank_file",
        "intake_identity_file",
        f"archive_{id_version_key}",
    ):
        assert client.get(f"{base_url}/{blocked_key}").status_code == 404


@pytest.mark.django_db
def test_full_hr_privileged_actor_still_receives_no_pii_from_project_profile(output_fixture):
    f = output_fixture
    activate_granular_permissions()
    for code in (
        "annotation.view_project",
        "hr.view_people",
        "hr.review_onboarding_materials",
        "hr.view_person_sensitive_profile",
        "hr.view_person_material_attachments",
    ):
        grant_operation(f.person, code, "all")
    f.project.is_legacy = False
    f.project.project_origin = "HISTORICAL_IMPORT"
    f.project.save(update_fields=["is_legacy", "project_origin"])
    member, _ = _create_member_with_pii_sources(f.project, f.person, f.actor)

    client = _login_client(f.actor)
    # 对照确认：持全量 HR 敏感权限的账号调人事主库可见隐私（证件号默认脱敏），项目画像绝不下发。
    hr_resp = client.get(f"/api/v1/hr/people/{member.pk}")
    assert hr_resp.status_code == 200
    assert hr_resp.json()["dossier"]["values"]["phone"] == "13800138000"
    assert hr_resp.json()["dossier"]["values"]["identity_number"] == "**************1234"

    response = client.get(
        f"/api/v1/annotation-projects/projects/{f.project.pk}/personnel/person:{member.pk}/profile"
    )
    assert response.status_code == 200
    serialized = json.dumps(response.json(), ensure_ascii=False)
    for forbidden in (
        "13800138000",
        "保密家庭住址",
        "张紧急亲属",
        "500101199901011234",
        "6225880123456789",
        "personal-feishu-secret",
        "xuexinwang.pdf",
    ):
        assert forbidden not in serialized


@pytest.mark.django_db
def test_project_profile_enforces_scope_membership_and_unlinked_identities(
    output_fixture, settings
):
    f = output_fixture
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_project", "self")
    f.project.is_legacy = False
    f.project.project_origin = "HISTORICAL_IMPORT"
    f.project.save(update_fields=["is_legacy", "project_origin"])

    outsider = Person.objects.create(employee_no="MCE00099999", name="项目外员工")
    other_actor, other_pm = create_ready_actor(settings, suffix="other-pm")
    other_project = models.Project.objects.create(
        project_code="OTHER-PROF",
        project_name="他人项目",
        customer=f.project.customer,
        pm=other_pm,
        status="OPERATING",
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )
    models.ProjectMember.objects.create(
        project=other_project,
        person=outsider,
        member_type="INTERNAL",
        status="ACTIVE",
        joined_at=timezone.now(),
        project_role="MEMBER",
        work_type="标注",
        name_snapshot=outsider.name,
    )
    external = models.ExternalWorkSubject.objects.create(
        subject_code="EXT9001",
        display_name="外部成员",
        subject_type="PART_TIME_PERSON",
        identity_status="UNVERIFIED",
    )
    models.ProjectMember.objects.create(
        project=f.project,
        external_subject=external,
        member_type="EXTERNAL",
        status="ACTIVE",
        joined_at=timezone.now(),
        project_role="MEMBER",
        work_type="标注",
        name_snapshot=external.display_name,
    )
    candidate = Candidate.objects.create(
        training_project=f.project,
        status="ACTIVE",
        details={"name": "未建档候选人", "training_plan": ["晨星计划"]},
    )

    client = _login_client(f.actor)
    # 同项目内不可查询不在本项目名单里的员工
    assert (
        client.get(
            f"/api/v1/annotation-projects/projects/{f.project.pk}/personnel/person:{outsider.pk}/profile"
        ).status_code
        == 404
    )
    # 不可查询无权访问的其他项目
    assert client.get(
        f"/api/v1/annotation-projects/projects/{other_project.pk}/personnel/person:{outsider.pk}/profile"
    ).status_code in (403, 404)
    # 外部人员和未建档候选人返回项目侧资料且不误匹配主库人员
    ext_resp = client.get(
        f"/api/v1/annotation-projects/projects/{f.project.pk}/personnel/external:{external.pk}/profile"
    )
    assert ext_resp.status_code == 200
    ext_body = ext_resp.json()
    assert ext_body["has_master_profile"] is False
    assert ext_body["member_type"] == "EXTERNAL"
    assert ext_body["identity_status"] == "UNVERIFIED"
    assert ext_body["background"] is None

    cand_resp = client.get(
        f"/api/v1/annotation-projects/projects/{f.project.pk}/personnel/candidate:{candidate.pk}/profile"
    )
    assert cand_resp.status_code == 200
    cand_body = cand_resp.json()
    assert cand_body["has_master_profile"] is False
    assert cand_body["background"] is None
    assert cand_body["special_plans"] == ["晨星计划"]
    assert other_actor is not None


@pytest.mark.django_db
def test_personnel_project_profile_fields_handles_conflicts_timestamps_and_employee_no_change():
    person = Person.objects.create(employee_no="MCE00090002", name="快照边界员工")
    snap = FeishuPersonnelSourceSnapshot.objects.create(
        person=person,
        source="FEISHU_PERSONNEL_MASTER",
        state=FeishuPersonnelSourceSnapshot.State.FAILED,
        source_record_id="rec-90002",
        employee_no_snapshot="MCE00090002",
        last_success_at=timezone.now(),
        snapshot={
            "工作号": "work-a",
            "飞书账号": "work-b",
            "毕业年月": 1719763200000,  # 2024-07-01T00:00:00+08:00
            "邮箱": [{"text": "a@muchen.test"}],
            "联系电话": "13899998888",
        },
    )
    fields = integration_services.personnel_project_profile_fields(person.pk)
    assert fields["company_feishu_account"] == "work-a / work-b"
    assert fields["company_feishu_account_conflict"] is True
    assert fields["graduation"] == "2024-07-01"
    assert fields["work_email"] == "a@muchen.test"
    assert "13899998888" not in json.dumps(fields, ensure_ascii=False)

    # 工号变更后不再读取旧快照
    person.employee_no = "MCE00090003"
    person.save(update_fields=["employee_no"])
    stale_fields = integration_services.personnel_project_profile_fields(person.pk)
    assert stale_fields["work_email"] is None
    assert stale_fields["company_feishu_account"] is None
    assert stale_fields["company_feishu_account_conflict"] is False
    assert snap.pk is not None
