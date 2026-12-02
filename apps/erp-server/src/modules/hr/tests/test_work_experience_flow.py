from datetime import timedelta
from hashlib import sha256
from unittest.mock import Mock

import pytest
from django.utils import timezone

from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.candidate_sample_schemas import OnboardingPreparationInput
from modules.hr.models import (
    Candidate,
    CandidateSourceRecord,
    PendingOnboarding,
    Person,
    WorkExperienceJob,
)
from modules.integration import services as integration
from modules.integration.use_cases import work_experience_sources
from modules.integration.use_cases.work_experience_sources import ResumeSource

from .test_formal_candidates import initialize, submit
from .test_formal_onboarding_registration import activate, materials, prepare
from .test_formal_onboarding_registration import formal_case as formal_case
from .test_work_experience_rules import chapter_nine as chapter_nine

pytestmark = pytest.mark.django_db
OLD = {"file_token": "old-resume", "name": "old.txt", "upload_time": 10}
LATEST = {"file_token": "new-resume", "name": "latest.txt", "upload_time": 20}
State = WorkExperienceJob.State


@pytest.fixture
def work_enabled(settings, monkeypatch):
    settings.WORK_EXPERIENCE_ENABLED = True
    settings.WORK_EXPERIENCE_RETRY_SECONDS = 30
    delayed = Mock()
    monkeypatch.setattr("modules.hr.tasks.process_work_experience_task.delay", delayed)
    return delayed


@pytest.fixture
def provider(chapter_nine):
    text, facts = chapter_nine
    return Mock(read_text=Mock(return_value=text), extract_facts=Mock(return_value=facts))


@pytest.fixture
def candidate_download(monkeypatch):
    attachment = {"name": "latest.txt", "content": "模拟简历".encode()}
    download = Mock(return_value=attachment)
    monkeypatch.setattr(work_experience_sources, "read_candidate_attachment", download)
    return download


def candidate_with_resume(key, *, details=None, status="ACTIVE"):
    candidate = Candidate.objects.create(
        source_key=f"feishu-candidate:{'a' * 64}:{key}",
        status=status,
        details=details or {},
    )
    CandidateSourceRecord.objects.create(
        candidate=candidate,
        source="a" * 64,
        record_id=key,
        disposition="internal",
        snapshot={"resume_attachment": [LATEST, OLD]},
    )
    return candidate


def test_intake_commit_queues_once_and_selects_the_latest_attachment(
    work_enabled,
    provider,
    candidate_download,
    django_capture_on_commit_callbacks,
):
    initialize()
    with django_capture_on_commit_callbacks(execute=True):
        submit("workResumeIntake", resume_attachment=[LATEST, OLD])
        candidate = CandidateSourceRecord.objects.get(record_id="workResumeIntake").candidate
        job = WorkExperienceJob.objects.get(candidate=candidate)
        work_enabled.assert_not_called()
    work_enabled.assert_called_once_with(job.pk)
    assert services.process_work_experience(job.pk, provider=provider) == State.GENERATED
    assert services.process_work_experience(job.pk, provider=provider) is None
    candidate_download.assert_called_once_with(
        "a" * 64,
        "workResumeIntake",
        "resume_attachment",
        sha256(b"new-resume").hexdigest(),
        max_bytes=10 * 1024 * 1024,
        expected_field_id="fldPzCOSU0",
    )
    candidate.refresh_from_db()
    job.refresh_from_db()
    assert "约 6 个月" in candidate.work_experience_summary
    assert (
        "字幕" in candidate.work_experience_summary
        and "语音转写" in candidate.work_experience_summary
    )
    assert job.attachment_fingerprint == sha256(b"new-resume").hexdigest()
    assert job.reason == "onboarding_link_missing"
    assert (
        BusinessOperation.objects.filter(
            action="hr.work_experience_processed", object_id=str(job.pk)
        ).count()
        == 1
    )


def test_backfill_checkpoint_skips_ineligible_records_and_distinguishes_empty_from_failure(
    work_enabled,
    provider,
    candidate_download,
    monkeypatch,
    django_capture_on_commit_callbacks,
):
    fulltime = Person.objects.create(
        name="正常全职", employee_no="F1", employment_status="EMPLOYED"
    )
    intern = Person.objects.create(
        name="正常实习",
        employee_no="I1",
        employment_status="EMPLOYED",
        employment_type="在校实习生",
    )
    old = Person.objects.create(name="已离职", employee_no="L1", employment_status="LEFT")
    populated = Person.objects.create(
        name="已有摘要",
        employee_no="G1",
        employment_status="EMPLOYED",
        work_experience_summary="原摘要。",
    )
    candidate = candidate_with_resume("stillInProgress")
    eliminated = candidate_with_resume("eliminated", details={"training_result": "淘汰"})
    rejected = candidate_with_resume("declined")
    PendingOnboarding.objects.create(
        details={
            "local_training_candidate_id": rejected.pk,
            "formal_candidate_source": rejected.source_key,
            "hr_preparation": {"hiring_intent": "DECLINED"},
        }
    )
    others = [
        (old, "person"),
        (populated, "person"),
        (eliminated, "candidate"),
        (rejected, "candidate"),
    ]
    download = Mock(return_value={"name": "test.png", "content": b"synthetic"})
    master_source = Mock(return_value=ResumeSource("d" * 64, download))
    monkeypatch.setattr(integration, "personnel_resume_source", master_source)
    with django_capture_on_commit_callbacks(execute=True):
        first = services.backfill_work_experience_page(kind="person", limit=1)
        second = services.backfill_work_experience_page(
            kind="person", after_id=first["last_id"], limit=10
        )
        candidates = services.backfill_work_experience_page(kind="candidate")
        repeat = services.backfill_work_experience_page(kind="candidate")
    assert first == {"scanned": 1, "scheduled": 1, "last_id": fulltime.pk}
    assert second == {"scanned": 1, "scheduled": 1, "last_id": intern.pk}
    assert candidates["scheduled"] == 1 and repeat["scheduled"] == 0
    assert work_enabled.call_count == 3
    for owner, field in others:
        assert not WorkExperienceJob.objects.filter(**{field: owner}).exists()
    stalled = WorkExperienceJob.objects.get(person=fulltime)
    empty = WorkExperienceJob.objects.get(person=intern)
    good = WorkExperienceJob.objects.get(candidate=candidate)
    failing_provider = Mock(
        read_text=Mock(side_effect=integration.ResumeError("ocr_timeout", retryable=True))
    )
    assert services.process_work_experience(stalled.pk, provider=failing_provider) == State.FAILED
    stalled.refresh_from_db()
    assert stalled.reason == "ocr_timeout" and stalled.available_at is not None
    empty_provider = Mock(
        read_text=Mock(return_value="技能：熟悉剪辑。项目名：字幕。"),
        extract_facts=Mock(return_value=[]),
    )
    assert services.process_work_experience(empty.pk, provider=empty_provider) == State.EMPTY
    assert services.process_work_experience(empty.pk, provider=provider) is None
    assert services.process_work_experience(good.pk, provider=provider) == State.GENERATED
    assert services.process_work_experience(stalled.pk, provider=provider) is None
    WorkExperienceJob.objects.filter(pk=stalled.pk).update(
        available_at=timezone.now() - timedelta(seconds=1)
    )
    with django_capture_on_commit_callbacks(execute=True):
        assert services.recover_work_experience() == 1
    work_enabled.assert_called_with(stalled.pk)
    assert services.process_work_experience(stalled.pk, provider=provider) == State.GENERATED
    master_source.assert_called_with(fulltime.employee_no, "d" * 64)
    stalled.refresh_from_db()
    assert stalled.attempts == 2 and stalled.available_at is None
    populated.refresh_from_db()
    intern.refresh_from_db()
    assert (
        populated.work_experience_summary == "原摘要。" and intern.work_experience_summary is None
    )
    assert BusinessOperation.objects.filter(
        action="hr.work_experience_processed", object_id=str(stalled.pk), reason="ocr_timeout"
    ).exists()


@pytest.mark.parametrize(
    "details",
    [
        {"first_day_status": "培训中-淘汰"},
        {"training_result": "放弃入职"},
        {"source_status": "入职前流失"},
    ],
)
def test_backfill_skips_terminal_status_from_feishu(work_enabled, details):
    candidate = candidate_with_resume("terminalSourceStatus", details=details)
    assert services.backfill_work_experience_page(kind="candidate")["scheduled"] == 0
    assert not WorkExperienceJob.objects.filter(candidate=candidate).exists()


def test_multi_attachment_filters_non_resume_files_before_download(
    work_enabled, candidate_download, provider
):
    candidate = candidate_with_resume("portfolioMix")
    source = candidate.formal_source
    source.snapshot = {
        "resume_attachment": [
            {"file_token": "video1", "name": "demo.mp4", "size": 50_000_000},
            {"file_token": "archive1", "name": "作品集.zip", "size": 80_000_000},
            {"file_token": "bigpdf1", "name": "大图集.pdf", "size": 20_000_000},
            {"file_token": "port1", "name": "个人作品集.pdf", "size": 3_000_000},
            {"file_token": "realResume", "name": "个人简历.pdf", "size": 240_000},
        ]
    }
    source.save(update_fields=["snapshot"])
    assert services.backfill_work_experience_page(kind="candidate")["scheduled"] == 1
    job = WorkExperienceJob.objects.get(candidate=candidate)
    assert services.process_work_experience(job.pk, provider=provider) == State.GENERATED
    candidate_download.assert_called_once_with(
        "a" * 64,
        "portfolioMix",
        "resume_attachment",
        sha256(b"realResume").hexdigest(),
        max_bytes=10 * 1024 * 1024,
        expected_field_id="fldPzCOSU0",
    )


def test_multi_attachment_deduplicates_identical_bytes(work_enabled, monkeypatch, provider):
    candidate = candidate_with_resume("dupBytes")
    source = candidate.formal_source
    source.snapshot = {
        "resume_attachment": [
            {"file_token": "dupA", "name": "简历.txt", "size": 100},
            {"file_token": "dupB", "name": "简历(1).txt", "size": 100},
        ]
    }
    source.save(update_fields=["snapshot"])
    download = Mock(return_value={"name": "简历.txt", "content": b"same-resume-bytes"})
    monkeypatch.setattr(work_experience_sources, "read_candidate_attachment", download)
    assert services.backfill_work_experience_page(kind="candidate")["scheduled"] == 1
    job = WorkExperienceJob.objects.get(candidate=candidate)
    assert services.process_work_experience(job.pk, provider=provider) == State.GENERATED
    assert download.call_count == 2
    assert provider.read_text.call_count == 1


def test_multi_attachment_merges_multipage_resume_screenshots(
    work_enabled, monkeypatch, chapter_nine
):
    text, facts = chapter_nine
    candidate = candidate_with_resume("multiPagePng", details={"name": "张倩"})
    source = candidate.formal_source
    source.snapshot = {
        "resume_attachment": [
            {"file_token": "imgPage2", "name": "image.png", "size": 200_000},
            {"file_token": "imgPage1", "name": "image.png", "size": 250_000},
        ]
    }
    source.save(update_fields=["snapshot"])
    files = {
        sha256(b"imgPage2").hexdigest(): {"name": "image.png", "content": b"\x89PNG\r\n\x1a\np2"},
        sha256(b"imgPage1").hexdigest(): {"name": "image.png", "content": b"\x89PNG\r\n\x1a\np1"},
    }
    monkeypatch.setattr(
        work_experience_sources,
        "read_candidate_attachment",
        Mock(side_effect=lambda _s, _r, _f, key, **_kw: files[key]),
    )
    ocr_by_bytes = {
        b"\x89PNG\r\n\x1a\np1": "个人简历 基本信息 姓名：张倩 教育背景 重庆邮电大学",
        b"\x89PNG\r\n\x1a\np2": text,
    }
    seen_merged = []
    local_provider = Mock(
        read_text=Mock(side_effect=lambda _name, content: ocr_by_bytes[content]),
        extract_facts=Mock(side_effect=lambda merged: (seen_merged.append(merged), facts)[1]),
    )
    assert services.backfill_work_experience_page(kind="candidate")["scheduled"] == 1
    job = WorkExperienceJob.objects.get(candidate=candidate)
    assert services.process_work_experience(job.pk, provider=local_provider) == State.GENERATED
    assert len(seen_merged) == 1
    assert seen_merged[0].startswith("个人简历 基本信息")
    assert "A 公司" in seen_merged[0]


def test_multi_attachment_ignores_certificate_and_unmarked_portfolio(
    work_enabled, monkeypatch, chapter_nine
):
    text, facts = chapter_nine
    candidate = candidate_with_resume("certAndPortfolio", details={"name": "陈明琼"})
    source = candidate.formal_source
    source.snapshot = {
        "resume_attachment": [
            {"file_token": "certImg", "name": "a64246d8.jpg", "size": 300_000},
            {"file_token": "unmarkedPort", "name": "陈明琼 26年应届生.pdf", "size": 3_000_000},
            {"file_token": "realRes", "name": "陈明琼 26年应届生 (1).pdf", "size": 180_000},
        ]
    }
    source.save(update_fields=["snapshot"])
    files = {
        sha256(b"certImg").hexdigest(): {"name": "a64246d8.jpg", "content": b"\xff\xd8\xffcert"},
        sha256(b"unmarkedPort").hexdigest(): {
            "name": "陈明琼 26年应届生.pdf",
            "content": b"portfolio-bytes",
        },
        sha256(b"realRes").hexdigest(): {
            "name": "陈明琼 26年应届生 (1).pdf",
            "content": b"resume-bytes",
        },
    }
    monkeypatch.setattr(
        work_experience_sources,
        "read_candidate_attachment",
        Mock(side_effect=lambda _s, _r, _f, key, **_kw: files[key]),
    )
    texts = {
        b"\xff\xd8\xffcert": "西南政法大学 陈明琼 参加 TEM8 考试 成绩合格 特此证明 证书编号 EV123",
        b"portfolio-bytes": "学生作品集 | 图文说明 作品集 From 陈明琼 海报设计 微电影展示",
        b"resume-bytes": f"姓名：陈明琼 教育背景 西南政法大学 工作经历 {text}",
    }
    extracted_inputs = []
    local_provider = Mock(
        read_text=Mock(side_effect=lambda _name, content: texts[content]),
        extract_facts=Mock(side_effect=lambda body: (extracted_inputs.append(body), facts)[1]),
    )
    assert services.backfill_work_experience_page(kind="candidate")["scheduled"] == 1
    job = WorkExperienceJob.objects.get(candidate=candidate)
    assert services.process_work_experience(job.pk, provider=local_provider) == State.GENERATED
    assert len(extracted_inputs) == 1
    assert "西南政法大学" in extracted_inputs[0] and "学生作品集" not in extracted_inputs[0]


def test_multi_attachment_rejects_different_person_mixup(work_enabled, monkeypatch, provider):
    candidate = candidate_with_resume("mixedNames", details={"name": "苏龙佳"})
    source = candidate.formal_source
    source.snapshot = {
        "resume_attachment": [
            {"file_token": "pA", "name": "【线上实习生】苏龙佳 26年应届生.pdf", "size": 200_000},
            {"file_token": "pB", "name": "【文科实习生】黄雨馨 27年应届生.pdf", "size": 190_000},
        ]
    }
    source.save(update_fields=["snapshot"])
    files = {
        sha256(b"pA").hexdigest(): {
            "name": "【线上实习生】苏龙佳 26年应届生.pdf",
            "content": b"person-a",
        },
        sha256(b"pB").hexdigest(): {
            "name": "【文科实习生】黄雨馨 27年应届生.pdf",
            "content": b"person-b",
        },
    }
    monkeypatch.setattr(
        work_experience_sources,
        "read_candidate_attachment",
        Mock(side_effect=lambda _s, _r, _f, key, **_kw: files[key]),
    )
    texts = {
        b"person-a": "姓名：苏龙佳 教育背景 河南农业大学 工作经历 负责字幕审核",
        b"person-b": "姓名：黄雨馨 教育背景 成都大学 工作经历 负责教学资料整理",
    }
    local_provider = Mock(
        read_text=Mock(side_effect=lambda _name, content: texts[content]),
        extract_facts=Mock(),
    )
    assert services.backfill_work_experience_page(kind="candidate")["scheduled"] == 1
    job = WorkExperienceJob.objects.get(candidate=candidate)
    assert services.process_work_experience(job.pk, provider=local_provider) == State.FAILED
    job.refresh_from_db()
    candidate.refresh_from_db()
    assert job.reason == "resume_identity_mismatch" and job.available_at is None
    assert candidate.work_experience_summary is None
    local_provider.extract_facts.assert_not_called()


def test_multi_attachment_rejects_same_name_different_school_conflict(work_enabled, monkeypatch):
    person = Person.objects.create(
        name="谭鑫", employee_no="TX-CONFLICT", employment_status="EMPLOYED"
    )
    download = Mock(
        return_value=[
            {"name": "谭鑫 4年.pdf", "content": b"tanxin-1"},
            {"name": "谭鑫 26年应届生.pdf", "content": b"tanxin-2"},
        ]
    )
    monkeypatch.setattr(
        integration,
        "personnel_resume_source",
        Mock(return_value=ResumeSource("e" * 64, download)),
    )
    texts = {
        b"tanxin-1": "姓名：谭鑫 教育经历 四川农业大学 本科 经济学 工作经历 项目助理",
        b"tanxin-2": "姓名：谭鑫 教育背景 重庆对外经贸学院 本科 电子科学与技术 实习经历 研发实习",
    }
    local_provider = Mock(
        read_text=Mock(side_effect=lambda _name, content: texts[content]),
        extract_facts=Mock(),
    )
    assert services.backfill_work_experience_page(kind="person")["scheduled"] == 1
    job = WorkExperienceJob.objects.get(person=person)
    assert services.process_work_experience(job.pk, provider=local_provider) == State.FAILED
    job.refresh_from_db()
    person.refresh_from_db()
    assert job.reason == "resume_identity_conflict" and job.available_at is None
    assert person.work_experience_summary is None
    local_provider.extract_facts.assert_not_called()


def test_multi_attachment_same_person_versions_selects_newest_by_doc_date(
    work_enabled, monkeypatch, chapter_nine
):
    from io import BytesIO

    from pypdf import PdfWriter

    text, facts = chapter_nine

    def pdf_with_date(mod_date):
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        writer.add_metadata({"/ModDate": mod_date})
        buf = BytesIO()
        writer.write(buf)
        return buf.getvalue()

    older_pdf = pdf_with_date("D:20250601100000+08'00'")
    newer_pdf = pdf_with_date("D:20260915100000+08'00'")
    person = Person.objects.create(name="夏敬岚", employee_no="XJL-1", employment_status="EMPLOYED")
    monkeypatch.setattr(
        integration,
        "personnel_resume_source",
        Mock(
            return_value=ResumeSource(
                "f" * 64,
                Mock(
                    return_value=[
                        {"name": "旧版.pdf", "content": older_pdf},
                        {"name": "新版.pdf", "content": newer_pdf},
                    ]
                ),
            )
        ),
    )
    texts = {
        older_pdf: "姓名：夏敬岚 教育背景 重庆邮电大学 工作经历 旧版后端开发",
        newer_pdf: f"姓名：夏敬岚 教育背景 重庆邮电大学 工作经历 {text}",
    }
    chosen = []
    local_provider = Mock(
        read_text=Mock(side_effect=lambda _name, content: texts[content]),
        extract_facts=Mock(side_effect=lambda body: (chosen.append(body), facts)[1]),
    )
    assert services.backfill_work_experience_page(kind="person")["scheduled"] == 1
    job = WorkExperienceJob.objects.get(person=person)
    assert services.process_work_experience(job.pk, provider=local_provider) == State.GENERATED
    assert len(chosen) == 1 and "A 公司" in chosen[0] and "旧版后端开发" not in chosen[0]


def test_retry_budget_is_bounded(work_enabled, candidate_download, settings):
    settings.WORK_EXPERIENCE_MAX_RETRIES = 2
    candidate = candidate_with_resume("retryBudget")
    assert services.backfill_work_experience_page(kind="candidate")["scheduled"] == 1
    job = WorkExperienceJob.objects.get(candidate=candidate)
    provider = Mock(
        read_text=Mock(side_effect=integration.ResumeError("ocr_timeout", retryable=True))
    )
    for attempt in range(1, 4):
        assert services.process_work_experience(job.pk, provider=provider) == State.FAILED
        job.refresh_from_db()
        assert job.attempts == attempt and job.reason == "ocr_timeout"
        if attempt < 3:
            assert job.available_at is not None
            WorkExperienceJob.objects.filter(pk=job.pk).update(available_at=timezone.now())
    assert job.available_at is None
    assert services.recover_work_experience() == 0
    assert services.process_work_experience(job.pk, provider=provider) is None
    assert candidate_download.call_count == provider.read_text.call_count == 3
    candidate.refresh_from_db()
    assert candidate.work_experience_summary is None


def _formal_job(case):
    _, _, candidate, _ = case
    source = candidate.formal_source
    source.snapshot = {**source.snapshot, "resume_attachment": [LATEST]}
    source.save(update_fields=["snapshot"])
    assert services.backfill_work_experience_page(kind="candidate")["scheduled"] == 1
    return WorkExperienceJob.objects.get(candidate=candidate)


@pytest.mark.parametrize(
    "timing",
    ["summary-first", "retry-after-registration", "register-during-ocr", "refuse-during-ocr"],
)
def test_formal_registration_and_extraction_converge(
    formal_case,
    work_enabled,
    provider,
    candidate_download,
    timing,
    django_capture_on_commit_callbacks,
):
    hr, row, candidate, preparation = formal_case
    job = _formal_job(formal_case)

    def register():
        with django_capture_on_commit_callbacks(execute=True):
            prepare(formal_case)
            activate(formal_case)
            materials(formal_case)
        row.refresh_from_db()
        assert row.person_id

    def during_ocr(*_):
        assert services.process_work_experience(job.pk, provider=provider) is None
        if timing == "refuse-during-ocr":
            row.refresh_from_db()
            services.save_onboarding_preparation(
                hr,
                row.pk,
                OnboardingPreparationInput(
                    **{**preparation, "hiring_intent": "DECLINED"},
                    expected_version=row.updated_at,
                    reason="合成验收：拒绝入职",
                ),
            )
        else:
            register()
        return provider.read_text.return_value

    if timing == "summary-first":
        assert services.process_work_experience(job.pk, provider=provider) == State.GENERATED
        register()
    elif timing == "retry-after-registration":
        provider.read_text.side_effect = integration.ResumeError("ocr_timeout", retryable=True)
        assert services.process_work_experience(job.pk, provider=provider) == State.FAILED
        register()
        assert row.person.work_experience_summary is None
        provider.read_text.side_effect = None
        WorkExperienceJob.objects.filter(pk=job.pk).update(
            available_at=timezone.now() - timedelta(seconds=1)
        )
        assert services.process_work_experience(job.pk, provider=provider) == State.GENERATED
    else:
        provider.read_text.side_effect = during_ocr
        expected = State.SKIPPED if timing == "refuse-during-ocr" else State.GENERATED
        assert services.process_work_experience(job.pk, provider=provider) == expected
    assert services.process_work_experience(job.pk, provider=provider) is None
    row.refresh_from_db()
    candidate.refresh_from_db()
    if timing == "refuse-during-ocr":
        assert row.person_id is None
        assert not Person.objects.filter(employee_no=candidate.details["employee_no"]).exists()
    else:
        assert Person.objects.filter(employee_no=candidate.details["employee_no"]).count() == 1
        assert row.person.work_experience_summary == candidate.work_experience_summary
        assert "语音转写" in row.person.work_experience_summary
        assert provider.extract_facts.call_count == 1


def test_broken_link_never_writes_into_the_named_person(work_enabled, provider, candidate_download):
    candidate = candidate_with_resume("ambiguous", details={"recruitment_number": "REC-WE"})
    person = Person.objects.create(
        name="同名", employee_no="NO-PROOF", employment_status="EMPLOYED"
    )
    PendingOnboarding.objects.create(
        person=person,
        details={
            "local_training_candidate_id": candidate.pk,
            "formal_candidate_source": candidate.source_key,
        },
    )
    services.backfill_work_experience_page(kind="candidate")
    job = WorkExperienceJob.objects.get(candidate=candidate)
    assert services.process_work_experience(job.pk, provider=provider) == State.GENERATED
    person.refresh_from_db()
    job.refresh_from_db()
    assert person.work_experience_summary is None and job.reason == "onboarding_link_conflict"
