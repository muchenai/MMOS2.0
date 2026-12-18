"""经办、财务、只读与范围不足的真实授权；档案、五类预警、退费和失败恢复。"""

from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)

from modules.hr.models import PersonnelChange
from modules.integration.models import FeishuPersonnelSourceSnapshot
from modules.payroll import cli_coverage
from modules.payroll import coverage_services as svc
from modules.payroll import models as m
from modules.payroll.models.benefit_coverage import CoverageNotice, CoverageProfile, CoverageTask
from modules.payroll.tests.test_benefit_coverage import (
    DAY,
    MONTH,
    generate,
    human,
    submit,
    success,
    write,
)
from modules.payroll.tests.test_benefit_coverage import env as env
from modules.payroll.use_cases import coverage_notices

pytestmark = pytest.mark.django_db


def test_actual_monthly_invoice_confirm_rechecks_roster_and_granular_rights(env, settings):
    admin, entity = env
    who = human(env, "STUDENT_INTERN")
    generate(admin, "LIABILITY")
    success(admin, "LIABILITY", CoverageTask.objects.get())
    activate_granular_permissions()

    def operator(suffix, permission=None, scope="all"):
        u, p = create_ready_actor(settings, suffix=suffix)
        attach_company_fixture(p)
        grant_operation(p, "payroll.view_intern_liability", scope=scope)
        if permission:
            grant_operation(p, permission, scope=scope)
        return u

    mgr = operator("cover-manager", "payroll.manage_intern_liability")
    finance = operator("cover-confirm", "payroll.confirm_liability_bills")
    self_only = operator("cover-self", scope="self")
    with pytest.raises(PermissionDenied):
        svc.workspace(self_only, kind="LIABILITY", month="2026-12", person_id=who.pk)
    with pytest.raises(PermissionDenied):
        svc.workspace(mgr, kind="FUND", month="2026-12")
    req = {
        "month": "2026-12",
        "entity_id": entity.pk,
        "declared_premium": "17.50",
        "declared_refund": "0",
        "rows": [{"employee_no": who.employee_no, "premium": "17.50", "refund": "0"}],
    }
    with pytest.raises(PermissionDenied):
        write(finance, "LIABILITY", "bill-stage", **req)
    bill = write(mgr, "LIABILITY", "bill-stage", **req)
    with pytest.raises(PermissionDenied):
        write(mgr, "LIABILITY", "bill-confirm", bill_id=bill["object_id"], expected_version=1)
    settings.PAYROLL_BENEFIT_COVERAGE_CONFIG["months"]["2026-12"]["LIABILITY"]["version"] = (
        "synthetic-other"
    )
    with pytest.raises(HttpError, match="重新登记"):
        write(finance, "LIABILITY", "bill-confirm", bill_id=bill["object_id"], expected_version=1)
    fresh = write(mgr, "LIABILITY", "bill-stage", **req)
    canonical = {"kind": "LIABILITY", "bill_id": fresh["object_id"], "expected_version": 1}
    cmd = "payroll.coverage.bill-confirm"
    cli_coverage.cli_sensitive_preview(finance, cmd, canonical)
    ref, res = cli_coverage.cli_sensitive_execute(
        finance, cmd, canonical, key="confirmed-in-session", prepared=None
    )
    assert (
        res["status"] == "CONFIRMED" and cli_coverage.cli_sensitive_result(finance, cmd, ref) == res
    )
    with pytest.raises(PermissionDenied):
        cli_coverage.cli_sensitive_result(mgr, cmd, ref)
    assert svc.confirmed_employer_liability_amounts(MONTH, [entity.pk]) == {
        entity.pk: Decimal("17.50")
    }


def test_known_cancelled_refund_next_month_is_not_another_month_premium(env, settings):
    actor, entity = env
    p = human(env, "STUDENT_INTERN")
    generate(actor, "LIABILITY")
    success(actor, "LIABILITY", CoverageTask.objects.get())
    profile = CoverageProfile.objects.get()
    stop = write(
        actor,
        "LIABILITY",
        "request",
        profile_id=profile.pk,
        expected_version=profile.version,
        action="STOP",
        event_on=DAY,
        fee_month="2026-12",
        reason="合成手工退保记录",
    )
    success(actor, "LIABILITY", CoverageTask.objects.get(pk=stop["object_id"]))
    # 没有新 HR 生效事件，次日巡检不会重新加回人工停保者。
    assert generate(actor, "LIABILITY")["rows"] == []
    months = settings.PAYROLL_BENEFIT_COVERAGE_CONFIG["months"]
    months["2027-01"] = deepcopy(months["2026-12"])
    months["2027-01"]["LIABILITY"]["refund_mode"] = "NEXT_MONTH_CREDIT"
    req = {
        "month": "2027-01",
        "entity_id": entity.pk,
        "declared_premium": "17.50",
        "declared_refund": "3.00",
        "rows": [{"employee_no": p.employee_no, "premium": "17.50", "refund": "3.00"}],
    }
    with pytest.raises(HttpError, match="仅允许上月退费"):
        write(actor, "LIABILITY", "bill-stage", **req)
    req["declared_premium"] = req["rows"][0]["premium"] = "0.00"
    bill = write(actor, "LIABILITY", "bill-stage", **req)
    write(actor, "LIABILITY", "bill-confirm", bill_id=bill["object_id"], expected_version=1)
    assert svc.confirmed_employer_liability_amounts(date(2027, 1, 1), [entity.pk]) == {
        entity.pk: Decimal("-3.00")
    }
    months["2026-12"]["LIABILITY"].update(
        refund_mode="CALENDAR_PRORATA", refund_starts="DAY_AFTER_STOP"
    )
    req.update(month="2026-12", declared_refund="6.21")
    req["rows"][0]["refund"] = "6.21"
    assert write(actor, "LIABILITY", "bill-stage", **req)["status"] == "REVIEW"  # 17.50 × 11 / 31


def test_location_change_requires_effective_fact_missing_master_does_not_void_and_notify_recovers(
    env, monkeypatch
):
    actor, _ = env
    p = human(env, "STUDENT_INTERN")
    generate(actor, "LIABILITY")
    t = CoverageTask.objects.get()
    FeishuPersonnelSourceSnapshot.objects.filter(person=p).update(state="FAILED")
    generate(actor, "LIABILITY")
    t.refresh_from_db()
    assert t.status == "PENDING"
    with pytest.raises(HttpError):
        submit(actor, "LIABILITY", t)
    FeishuPersonnelSourceSnapshot.objects.filter(person=p).update(state="AVAILABLE")
    svc.scan("LIABILITY", DAY)
    n = CoverageNotice.objects.get(code="LIABILITY_UNINSURED")

    def uncertain(*args, **kwargs):
        raise OSError("合成网络结果未知")

    monkeypatch.setattr(coverage_notices.integration, "send_hr_user_notice", uncertain)
    assert svc.deliver_notice(n.pk) == "UNKNOWN"
    write(
        actor,
        "LIABILITY",
        "retry",
        notice_id=n.pk,
        expected_attempts=1,
        verified_not_delivered=True,
    )
    monkeypatch.setattr(coverage_notices.integration, "send_hr_user_notice", lambda *a, **kw: True)
    assert svc.deliver_notice(n.pk) == "SENT"
    success(actor, "LIABILITY", t)
    p.work_location = "线上"
    p.save(update_fields=["work_location"])
    assert not generate(actor, "LIABILITY")["rows"]
    PersonnelChange.objects.create(
        person=p,
        status="APPLIED",
        change_type="WORK_LOCATION_CHANGE",
        effective_at=timezone.make_aware(datetime(2026, 12, 19)),
    )
    assert [(r["action"], r["source"]) for r in generate(actor, "LIABILITY")["rows"]] == [
        ("STOP", "STOP_TRANSFER_ONLINE")
    ]


def test_invalid_receipt_rejected_and_export_revalidates_current_eligibility(env):
    actor, entity = env
    p = human(env, "STUDENT_INTERN")
    generate(actor, "LIABILITY")
    t = CoverageTask.objects.get()
    submit(actor, "LIABILITY", t)
    with pytest.raises(HttpError, match="可读"):
        write(
            actor,
            "LIABILITY",
            "evidence",
            task_id=t.pk,
            expected_version=t.version,
            upload=SimpleUploadedFile("f.pdf", b"%PDF-1.4 fake %%EOF"),
        )
    exported = write(actor, "LIABILITY", "export", entity_id=entity.pk, month="2026-12")
    assert p.employee_no in exported["content"]
    p.employment_status = "LEFT"
    p.save(update_fields=["employment_status"])
    with pytest.raises(HttpError, match="依据已变化"):
        svc.result(actor, "LIABILITY", "export", exported["id"])


def test_five_fund_alerts_consider_both_sides_and_failed_source_rows(env, settings):
    from modules.payroll.use_cases.coverage_read import fund_alerts

    actor, entity = env
    missing, paid, over = [human(env) for _ in range(3)]

    # 构造已归档旧正常实缴事实；行级异常使用预检行，不能变成实际扣款。
    def posted(month, values):
        b = m.PayrollStatutoryBatch.objects.create(
            salary_month=month, fee_month=month, entity=entity, staged_by=actor
        )
        for person, personal, employer in values:
            m.PayrollStatutoryPosting.objects.create(
                batch=b,
                person=person,
                salary_month=month,
                fee_month=month,
                kind="FUND",
                personal=personal,
                employer=employer,
            )
        b.status = "CONFIRMED"
        b.confirmed_by = actor
        b.confirmed_at = timezone.now()
        b.save()
        return b

    posted(date(2026, 11, 1), [(paid, 1, 1)])
    posted(MONTH, [(paid, 1, 30), (over, 5, 6)])
    settings.PAYROLL_STATUTORY_IMPORT_CONFIG = {
        "version": "synthetic",
        "rules": {},
        "periods": [
            {
                "kind": "FUND",
                "entity_id": entity.pk,
                "salary_month": "2026-12",
                "fee_month": "2026-12",
                "source_ref": "synthetic",
                "source_sha256": [],
                "person_ids": [missing.pk, paid.pk],
            }
        ],
    }
    b = m.PayrollStatutoryBatch.objects.create(
        salary_month=MONTH, fee_month=MONTH, entity=entity, staged_by=actor
    )
    f = m.PayrollStatutoryFile.objects.create(
        batch=b, index=1, fingerprint="f" * 64, template="FUND_CHENGDU"
    )
    for i, code in enumerate(("name_mismatch", "invalid_document"), 1):
        m.PayrollStatutoryRow.objects.create(file=f, number=i, issue=code)
    alerts, ledger = fund_alerts(MONTH, {"variance_amount": "10"})
    assert {a["code"] for a in alerts} == {
        "FUND_MISSING",
        "FUND_OVERPAID",
        "FUND_NAME_MISMATCH",
        "FUND_DOCUMENT",
        "FUND_AMOUNT_VARIANCE",
    }
    assert len(ledger) == 2


def test_receipt_archival_recovers_with_same_private_object_and_no_repeated_effect(
    env, monkeypatch
):
    from hashlib import sha256
    from io import BytesIO

    from django.core.files.base import ContentFile
    from django.core.files.storage import default_storage
    from PIL import Image

    from modules.payroll.models.benefit_coverage import CoverageEvidence

    actor, _ = env
    human(env, "STUDENT_INTERN")
    generate(actor, "LIABILITY")
    task = CoverageTask.objects.get()
    submit(actor, "LIABILITY", task)
    buffer = BytesIO()
    Image.new("RGB", (4, 4), color=(17, 36, 58)).save(buffer, "PNG")
    params = {"task_id": task.pk, "expected_version": task.version}
    staged = write(
        actor,
        "LIABILITY",
        "evidence",
        **params,
        upload=SimpleUploadedFile("cover.png", buffer.getvalue()),
    )
    evidence = CoverageEvidence.objects.get(pk=staged["object_id"])
    with monkeypatch.context() as mp:

        def unavailable(*args, **kwargs):
            raise OSError("synthetic storage offline")

        mp.setattr(default_storage, "save", unavailable)
        assert not svc.archive_evidence(evidence.pk)
    with pytest.raises(HttpError, match="归档"):
        write(
            actor,
            "LIABILITY",
            "receipt",
            **params,
            evidence_id=evidence.pk,
            success=True,
            effective_on=DAY,
            fee_month="2026-12",
        )
    staged_bytes = bytes(evidence.encrypted_stage)
    assert staged_bytes != buffer.getvalue()
    path = f"payroll/coverage/receipts/{evidence.pk}/{sha256(staged_bytes).hexdigest()}.enc"
    assert default_storage.save(path, ContentFile(staged_bytes)) == path
    assert svc.archive_evidence(evidence.pk) and svc.archive_evidence(evidence.pk)
    evidence.refresh_from_db()
    assert evidence.storage_path == path and evidence.encrypted_stage is None
    out = write(
        actor,
        "LIABILITY",
        "receipt",
        **params,
        evidence_id=evidence.pk,
        success=True,
        effective_on=DAY,
        fee_month="2026-12",
    )
    assert out["status"] == "SUCCESS"
