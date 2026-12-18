"""§9/§5.4 定向 PostgreSQL 测试：从合成归档行开始，不伪造或验收真实终审。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from hashlib import sha256
from io import BytesIO
from threading import Barrier
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import DatabaseError, close_old_connections, connections, transaction
from ninja.errors import HttpError
from openpyxl import load_workbook
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)

from modules.hr.models import Person
from modules.iam.models import BusinessPermissionCutover, User
from modules.iam.services import business_permission_dependencies
from modules.payroll import cli_payslips as cli
from modules.payroll import models as m
from modules.payroll import services
from modules.payroll.tests.test_payslip_files import config, fake_row
from modules.payroll.use_cases.close_crypto import freeze_identity
from modules.payroll.use_cases.payslip_register import EXPORT, MANAGE, SETTLE, SUMMARY, VIEW

pytestmark = pytest.mark.django_db
MONTH = "2027-01"
DATE = date(2027, 1, 1)


def actor(name, *perms):
    user = User.objects.create(username=name)
    for perm in perms:
        for code in (perm, *business_permission_dependencies(perm)):
            app, codename = code.split(".")
            user.user_permissions.add(
                Permission.objects.get(content_type__app_label=app, codename=codename)
            )
    return user


@pytest.fixture
def records(settings):
    settings.PAYROLL_CLOSE_ACTIVE_KEY = "test"
    settings.PAYROLL_CLOSE_ENCRYPTION_KEYS = {"test": Fernet.generate_key().decode()}
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.InMemoryStorage"}}
    settings.PAYROLL_FINAL_EXPORT_CONFIG = {
        kind: config(kind, "SHEETS") for kind in ("BANK", "TAX")
    }
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "LEGACY"})
    manager = actor("payslip-synthetic-manager", MANAGE, VIEW)
    draft = m.MonthlyPayrollDraft.objects.create(
        cycle=m.PayrollAttendanceCycle.objects.create(month=DATE, status="SEALED"), state="LOCKED"
    )
    persons = [Person.objects.create(employee_no=f"SYN-PS-{i}", name="合成甲") for i in range(2)]

    def close(version=1, *, change=False):
        with transaction.atomic():
            calc = m.PayrollCalculation.objects.create(
                draft=draft,
                revision=version,
                version=version,
                digest=f"synthetic-{version}",
                snapshot={},
                actor=manager,
            )
            c = m.PayrollCloseVersion.objects.create(
                calculation=calc,
                draft=draft,
                month=DATE,
                version=version,
                digest=calc.digest,
                locked_by=manager,
                totals={},
                reason="内部更正依据，仅行政可见" if version > 1 else "",
                approval_ref=f"TEST-ONLY-{version}",
                approval_evidence={"synthetic_fixture": True},
            )
            for i, person in enumerate(persons):
                r = fake_row(person.pk)
                r.update(
                    name=person.name,
                    employee_no=person.employee_no,
                    employment_status="LEFT" if i == 0 else "EMPLOYED",
                )
                r["columns"].update(C=person.employee_no, BC="****0088", BE="********0001", BF=None)
                if change and i == 0:
                    r["columns"].update(AA="101", AU="111", BB="88.50")
                    r["settlement_allocations"]["TAX"][0]["columns"]["AU"] = "111"
                    r["settlement_allocations"]["BANK"][0]["columns"]["BB"] = "88.50"
                key, cipher = freeze_identity(
                    "00000000000000000088", "00SYN-PASSPORT", "00000000001"
                )
                m.PayrollCloseRow.objects.create(
                    close=c, person=person, snapshot=r, key_version=key, identity_ciphertext=cipher
                )
            draft.state = "LOCKED"
            draft.save(update_fields=["state"])
            services.payslips.open_generation(c.pk)
            return c

    return manager, persons, draft, close


def generated(user, close_id, **kw):
    return services.payslips.generate(user, close_id=close_id, idempotency_key=uuid4(), **kw)


def request_file(user, close_id, kind, **kwargs):
    return services.payslips.request_export(
        user,
        close_id=close_id,
        kind=kind,
        formal=kind in {"BANK", "TAX"},
        idempotency_key=uuid4(),
        **kwargs,
    )


def read_file(user, jid, formal=False):
    response = services.payslips.download(user, jid, formal=formal)
    assert response["Cache-Control"] == "private, no-store"
    assert response["Content-Disposition"].startswith("attachment;")
    # 本测试直接调用服务，不发送 Django 的全局 request_finished 信号来关闭外层测试事务。
    with response.file_to_stream:
        return b"".join(response.streaming_content)


def test_atomic_eligibility_rollback_and_generation_idempotency(
    records, django_capture_on_commit_callbacks
):
    user, _, _, close = records
    with (
        django_capture_on_commit_callbacks() as callbacks,
        pytest.raises(RuntimeError),
        transaction.atomic(),
    ):
        close()
        raise RuntimeError("合成事务回滚")
    assert (
        not callbacks
        and not m.PayslipEligibility.objects.exists()
        and not m.PayrollCloseVersion.objects.exists()
    )
    c = close()
    assert m.PayslipEligibility.objects.count() == 2 and not m.PayslipVersion.objects.exists()
    key = uuid4()
    ref, out = cli.cli_write(
        user, "payroll.payslips.generate", {"close_id": c.pk, "idempotency_key": key}
    )
    assert (
        set(ref) == {"receipt_id"}
        and cli.cli_write_result(user, "payroll.payslips.generate", ref) == out
    )
    assert services.payslips.generate(user, close_id=c.pk, idempotency_key=key) == out
    with pytest.raises(HttpError, match="幂等键"):
        services.payslips.generate(user, close_id=c.pk, all_staff=True, idempotency_key=key)
    assert out["count"] == 2 and generated(user, c.pk)["count"] == 0
    assert m.PayslipVersion.objects.count() == 2
    view = actor("employee-view", VIEW)
    entry = services.payslips.ledger(view, month=MONTH, employment_status="LEFT")["items"][0]
    assert entry["employee_no"].startswith("SYN-PS-")
    assert "as_difference" not in services.payslips.preview(view, entry["id"])
    with pytest.raises(PermissionDenied):
        services.payslips.reconcile(view, entry["id"])
    assert services.payslips.reconcile(user, entry["id"])["as_difference"] == "12.5"


def test_relock_carries_only_unchanged_version_and_never_reopens_old_files(records):
    user, people, draft, close = records
    exporter = actor("slip-exporter", EXPORT)
    first = close()
    generated(user, first.pk)
    entries = list(m.PayslipEligibility.objects.filter(close=first).order_by("person_id"))
    job = request_file(exporter, first.pk, "SINGLE", file_format="PNG", person_id=people[0].pk)
    pending_job = request_file(exporter, first.pk, "EXCEL", file_format="XLSX")
    services.payslips.render_job(job["id"])
    assert read_file(exporter, job["id"]).startswith(b"\x89PNG")
    draft.state = "CALCULATED"
    draft.save(update_fields=["state"])
    for operation in (
        lambda: generated(user, first.pk),
        lambda: services.payslips.preview(user, entries[0].pk),
        lambda: read_file(exporter, job["id"]),
    ):
        with pytest.raises(HttpError) as error:
            operation()
        assert error.value.status_code == 409
    services.payslips.render_job(pending_job["id"])
    assert services.payslips.status(exporter, pending_job["id"], formal=False)["state"] == "FAILED"
    assert services.payslips.reconcile(user, entries[0].pk)["version"] == 1
    second = close(2, change=True)
    assert generated(user, second.pk)["count"] == 1
    after = list(m.PayslipEligibility.objects.filter(close=second).order_by("person_id"))
    assert after[0].slip.version == 2 and after[0].slip_id != entries[0].slip_id
    assert after[1].slip_id == entries[1].slip_id
    corrected = services.payslips.preview(user, after[0].pk)
    assert "重新核准" in corrected["reason"] and "内部更正依据" not in str(corrected)
    assert "内部更正依据" in services.payslips.reconcile(user, after[0].pk)["internal_reason"]
    with pytest.raises(HttpError):
        read_file(exporter, job["id"])
    assert generated(user, second.pk, all_staff=True)["count"] == 1
    assert m.PayslipVersion.objects.filter(close=second).count() == 2
    assert generated(user, second.pk, all_staff=True)["count"] == 0
    with pytest.raises(DatabaseError), transaction.atomic():
        m.PayslipVersion.objects.filter(pk=entries[0].slip_id).update(as_difference="89")


@pytest.mark.parametrize("v3_changed", [True, False])
def test_relock_compares_with_last_issued_when_intermediate_correction_not_generated(
    records, v3_changed
):
    user, people, _, close = records
    v1 = close()
    generated(user, v1.pk)
    original = m.PayslipEligibility.objects.get(close=v1, person_id=people[0].pk)
    v2 = close(2, change=True)
    assert m.PayslipEligibility.objects.get(close=v2, person_id=people[0].pk).slip_id is None
    v3 = close(3, change=v3_changed)
    row = m.PayslipEligibility.objects.get(close=v3, person_id=people[0].pk)
    assert bool(row.changed_groups) == v3_changed
    assert generated(user, v3.pk)["count"] == int(v3_changed)
    row.refresh_from_db()
    assert row.slip.version == (3 if v3_changed else 1)
    assert (row.slip_id == original.slip_id) != v3_changed
    assert not m.PayslipVersion.objects.filter(close=v2).exists()


def test_unchanged_unissued_rows_require_explicit_all_staff_after_relock(records):
    user, _, _, close = records
    close()
    second = close(2, change=True)
    assert generated(user, second.pk)["count"] == 1
    assert m.PayslipEligibility.objects.filter(close=second, slip__isnull=True).count() == 1
    assert generated(user, second.pk, all_staff=True)["count"] == 1


def test_private_formal_download_uses_frozen_ids_and_revalidates_perms_and_approved_template(
    records, settings
):
    manager, _, _, close = records
    c = close()
    finance = actor("formal-only", SETTLE)
    summary_only = actor("summary-only", SUMMARY)
    out = services.payslips.summary(summary_only, MONTH)
    assert (
        out["people"] == 2
        and out["BB"] == "175.00"
        and "items" not in out
        and "person_id" not in str(out)
    )
    for op in (
        lambda: services.payslips.ledger(summary_only, month=MONTH),
        lambda: request_file(summary_only, c.pk, "BANK"),
        lambda: request_file(manager, c.pk, "BANK"),
    ):
        with pytest.raises(PermissionDenied):
            op()
    job = request_file(finance, c.pk, "TAX")
    services.payslips.render_job(job["id"])
    record = m.PayslipExport.objects.get(pk=job["id"])
    assert record.state == "READY" and record.storage_key.endswith(".enc")
    with default_storage.open(record.storage_key) as stored:
        encrypted = stored.read()
        assert not encrypted.startswith(b"PK") and b"PASSPORT" not in encrypted
    downloaded = read_file(finance, record.pk, True)
    ws = load_workbook(BytesIO(downloaded)).active
    assert ws.cell(2, 4).value == "00SYN-PASSPORT"
    logs = m.PayrollSensitiveAuditLog.objects.filter(
        action="payslip.export.download", object_id=str(record.pk)
    )
    assert logs.get().export_sha256 == sha256(downloaded).hexdigest() == record.sha256
    assert "PASSPORT" not in str(logs.get().detail_json)
    with pytest.raises(DatabaseError), transaction.atomic():
        logs.update(reason="禁止改写")
    with pytest.raises(PermissionDenied):
        read_file(summary_only, record.pk, True)
    with pytest.raises(HttpError):
        read_file(actor("different-finance", SETTLE), record.pk, True)
    with pytest.raises(HttpError):
        read_file(actor("only-slip", EXPORT), record.pk, False)
    settings.PAYROLL_FINAL_EXPORT_CONFIG = {}
    with pytest.raises(HttpError, match="核准配置"):
        read_file(finance, record.pk, True)


def test_delivery_dispute_history_and_failed_worker_retry(records, monkeypatch):
    manager, people, _, close = records
    exporter = actor("slip-only", EXPORT)
    c = close()
    generated(manager, c.pk)
    entry = m.PayslipEligibility.objects.get(close=c, person_id=people[0].pk)
    job = request_file(exporter, c.pk, "SINGLE", person_id=entry.person_id, file_format="PDF")

    def register(action, note="", key=None):
        return services.payslips.register(
            manager,
            entry.pk,
            expected_slip_id=entry.slip_id,
            action=action,
            note=note,
            idempotency_key=key or uuid4(),
        )

    with pytest.raises(HttpError, match="状态"):
        register("DELIVERED")
    original = default_storage.save

    def unavailable(*args, **kwargs):
        raise OSError("测试：敏感诊断不得写入任务日志")

    monkeypatch.setattr(default_storage, "save", unavailable)
    assert services.payslips.render_job(job["id"])
    assert (
        services.payslips.status(exporter, job["id"], formal=False)["error_code"]
        == "FILE_GENERATION_FAILED"
    )
    monkeypatch.setattr(default_storage, "save", original)
    services.payslips.retry_export(exporter, job["id"], formal=False, idempotency_key=uuid4())
    services.payslips.render_job(job["id"])
    assert read_file(exporter, job["id"]).startswith(b"%PDF")
    key = uuid4()
    assert register("DELIVERED", "合成线下送达", key) == register("DELIVERED", "合成线下送达", key)
    register("OPEN", "合成线下异议")
    read_file(exporter, job["id"])
    assert m.PayslipEligibility.objects.get(pk=entry.pk).state == "DISPUTED"
    register("RESOLVE", "已线下说明并留痕")
    detail = services.payslips.reconcile(manager, entry.pk)
    assert detail["state"] == "DELIVERED"
    assert [e["action"] for e in detail["events"]] == [
        "EXPORTED",
        "DELIVERED",
        "OPEN",
        "EXPORTED",
        "RESOLVE",
    ]
    assert m.PayslipDispute.objects.filter(eligibility=entry).count() == 2
    exporter.user_permissions.clear()
    with pytest.raises(PermissionDenied):
        read_file(exporter, job["id"])


def test_granular_scopes_deny_out_of_scope_and_summary_does_not_authorize_individuals(
    records, settings
):
    manager, _, _, close = records
    c = close()
    generated(manager, c.pk)
    entry = m.PayslipEligibility.objects.filter(close=c).first()
    activate_granular_permissions()

    def granted(suffix, code, scope):
        user, person = create_ready_actor(settings, suffix=suffix)
        attach_company_fixture(person)
        for p in (code, *business_permission_dependencies(code)):
            grant_operation(person, p, scope=scope)
        return user

    summary_only = granted("payslip-summary", SUMMARY, "all")
    narrow = granted("payslip-narrow", VIEW, "self")
    viewer = granted("payslip-view", VIEW, "all")
    assert services.payslips.summary(summary_only, MONTH)["people"] == 2
    assert services.payslips.preview(viewer, entry.pk)["version"] == 1
    for user in (summary_only, narrow):
        with pytest.raises(PermissionDenied):
            services.payslips.preview(user, entry.pk)
    with pytest.raises(PermissionDenied):
        request_file(viewer, c.pk, "BANK")


def test_http_session_api_employee_preview_queued_download_and_revocation(
    records, settings, client, django_capture_on_commit_callbacks, monkeypatch
):
    from modules.iam.models import FeishuIdentity
    from modules.payroll.payslips_tasks import render_payroll_export

    _, _, _, close = records
    c = close()
    activate_granular_permissions()
    user, person = create_ready_actor(settings, suffix="slip-http")
    attach_company_fixture(person)
    codes = {VIEW, MANAGE, EXPORT}
    for code in set.union(codes, *(set(business_permission_dependencies(p)) for p in codes)):
        grant_operation(person, code)
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    base = "/api/v1/payroll/payslips"
    assert (
        client.post(
            base + "/generate",
            {"close_id": c.pk, "idempotency_key": str(uuid4())},
            content_type="application/json",
        ).status_code
        == 200
    )
    record = client.get(base + "/entries", {"month": MONTH, "employment_status": "LEFT"}).json()[
        "items"
    ][0]
    preview = client.get(f"{base}/entries/{record['id']}/preview")
    assert preview.status_code == 200 and preview["Cache-Control"] == "private, no-store"
    assert "as_difference" not in preview.json()
    assert client.get(f"{base}/entries/{record['id']}/reconcile").json()["as_difference"] == "12.5"
    # 验证实际 on_commit 与任务体，测试中不连接外部 broker。
    delivery = []

    def dispatch(job_id):
        delivery.append(job_id)
        return render_payroll_export.apply(args=(job_id,), throw=True)

    monkeypatch.setattr(render_payroll_export, "delay", dispatch)
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(
            base + "/exports",
            {
                "close_id": c.pk,
                "kind": "SINGLE",
                "person_id": record["person_id"],
                "file_format": "PDF",
                "idempotency_key": str(uuid4()),
            },
            content_type="application/json",
        )
        assert response.status_code == 200 and response.json()["state"] == "QUEUED"
        assert not delivery
    job_id = response.json()["id"]
    assert delivery == [job_id]
    blob = client.get(f"{base}/exports/{job_id}/download")
    assert blob.status_code == 200 and blob["Content-Type"] == "application/octet-stream"
    assert b"".join(blob.streaming_content).startswith(b"%PDF")
    assert client.get(f"{base}/settlements/{job_id}/download").status_code == 403


@pytest.mark.django_db(transaction=True)
def test_parallel_generation_never_duplicates_a_version(records):
    user, _, _, close = records
    c = close()
    barrier = Barrier(2, timeout=10)

    def run():
        close_old_connections()
        try:
            barrier.wait()
            return generated(user, c.pk)["count"]
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as workers:
        requests = [workers.submit(run) for _ in range(2)]
        assert sorted(r.result(timeout=25) for r in requests) == [0, 2]
    assert m.PayslipVersion.objects.count() == 2


@pytest.mark.parametrize(
    ("changed", "exported", "expected"),
    [(True, False, "GENERATED"), (True, True, "EXPORTED"), (False, False, "DELIVERED")],
)
def test_dispute_resolution_follows_reused_slip_delivery_evidence(
    records, changed, exported, expected
):
    manager, people, _, close = records
    exporter = actor("slip-reuse-exporter", EXPORT)
    person_id = people[0].pk

    def export(version):
        job = request_file(exporter, version.pk, "SINGLE", person_id=person_id, file_format="PDF")
        services.payslips.render_job(job["id"])
        assert read_file(exporter, job["id"]).startswith(b"%PDF")

    def register(entry, action):
        services.payslips.register(
            manager,
            entry.pk,
            expected_slip_id=entry.slip_id,
            action=action,
            note="核对本人明细",
            idempotency_key=uuid4(),
        )

    v1 = close()
    generated(manager, v1.pk)
    original = m.PayslipEligibility.objects.get(close=v1, person_id=person_id)
    export(v1)
    register(original, "DELIVERED")
    register(original, "OPEN")
    v2 = close(2, change=changed)
    generated(manager, v2.pk, all_staff=True)
    revised = m.PayslipEligibility.objects.get(close=v2, person_id=person_id)
    assert revised.slip_id != original.slip_id
    assert (revised.fingerprint != original.fingerprint) == changed
    if exported:
        export(v2)
    v3 = close(3, change=changed)
    reused = m.PayslipEligibility.objects.get(close=v3, person_id=person_id)
    assert reused.slip_id == revised.slip_id and reused.state == "DISPUTED"
    register(reused, "RESOLVE")
    reused.refresh_from_db()
    assert reused.state == expected


def test_disputes_survive_all_staff_regeneration_and_relock_with_full_history(records):
    manager, people, _, close = records
    exporter = actor("slip-dispute-exporter", EXPORT)
    v1 = close()
    generated(manager, v1.pk)
    e1_changed = m.PayslipEligibility.objects.get(close=v1, person_id=people[0].pk)
    e1_unchanged = m.PayslipEligibility.objects.get(close=v1, person_id=people[1].pk)
    for entry in (e1_changed, e1_unchanged):
        job = request_file(exporter, v1.pk, "SINGLE", person_id=entry.person_id, file_format="PDF")
        services.payslips.render_job(job["id"])
        assert read_file(exporter, job["id"]).startswith(b"%PDF")
        services.payslips.register(
            manager,
            entry.pk,
            expected_slip_id=entry.slip_id,
            action="DELIVERED",
            note="V1已送达",
            idempotency_key=uuid4(),
        )
    services.payslips.register(
        manager,
        e1_changed.pk,
        expected_slip_id=e1_changed.slip_id,
        action="OPEN",
        note="V1补贴金额异议",
        idempotency_key=uuid4(),
    )

    v2 = close(2, change=True)
    e2_changed = m.PayslipEligibility.objects.get(close=v2, person_id=people[0].pk)
    e2_unchanged = m.PayslipEligibility.objects.get(close=v2, person_id=people[1].pk)
    assert e2_unchanged.slip_id == e1_unchanged.slip_id and e2_unchanged.state == "DELIVERED"
    services.payslips.register(
        manager,
        e2_unchanged.pk,
        expected_slip_id=e2_unchanged.slip_id,
        action="OPEN",
        note="V2未变人员提出异议",
        idempotency_key=uuid4(),
    )
    assert generated(manager, v2.pk, all_staff=True)["count"] == 2
    e2_changed.refresh_from_db()
    e2_unchanged.refresh_from_db()
    assert e2_changed.slip_id != e1_changed.slip_id and e2_changed.state == "DISPUTED"
    assert e2_unchanged.slip_id != e1_unchanged.slip_id and e2_unchanged.state == "DISPUTED"

    # V1 历史核对不混入 V2 新登记的异议；V2 核对保留跨版本完整链路。
    v1_events = services.payslips.reconcile(manager, e1_unchanged.pk)["events"]
    assert [x["action"] for x in v1_events] == ["EXPORTED", "DELIVERED"]
    rec_unchanged = services.payslips.reconcile(manager, e2_unchanged.pk)
    assert rec_unchanged["state"] == "DISPUTED"
    assert [x["action"] for x in rec_unchanged["events"]] == ["EXPORTED", "DELIVERED", "OPEN"]
    services.payslips.register(
        manager,
        e2_unchanged.pk,
        expected_slip_id=e2_unchanged.slip_id,
        action="RESOLVE",
        note="已解释代扣明细",
        idempotency_key=uuid4(),
    )
    assert services.payslips.reconcile(manager, e2_unchanged.pk)["state"] == "DELIVERED"

    rec_changed = services.payslips.reconcile(manager, e2_changed.pk)
    assert rec_changed["state"] == "DISPUTED"
    assert [x["action"] for x in rec_changed["events"]] == ["EXPORTED", "DELIVERED", "OPEN"]
    services.payslips.register(
        manager,
        e2_changed.pk,
        expected_slip_id=e2_changed.slip_id,
        action="RESOLVE",
        note="已在V2更正补齐",
        idempotency_key=uuid4(),
    )
    e2_changed.refresh_from_db()
    assert e2_changed.state == "GENERATED"
