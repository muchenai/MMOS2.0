"""合成补发表的真实 Django 授权、合并历史、整批回滚、CLI 最小回执及并发验证。"""

import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from threading import Barrier
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, close_old_connections, connections, transaction
from django.test import Client
from ninja.errors import HttpError
from openpyxl import load_workbook
from tests.granular_helpers import grant_operation
from tests.test_cli_auth import pair, post
from tests.test_monthly_salary_batch2 import payload
from tests.test_monthly_salary_trial import _attendance, _cycle, _employee, _grant
from tests.test_monthly_salary_trial import identity as identity

from modules.assistant.models import CommandExecution
from modules.assistant.registry import RESTRICTED_READ_SCOPES
from modules.audit.models import BusinessOperation
from modules.hr.models import Person
from modules.payroll import services
from modules.payroll.models import (
    MonthlyPayrollDraft,
    MonthlySalaryAdjustment,
    PayrollArrearsImport,
    PayrollArrearsImportLine,
    PayrollSensitiveAuditLog,
)
from modules.payroll.use_cases.arrears_import import PERMISSION
from modules.payroll.use_cases.arrears_workbook import (
    GUIDE,
    HEADERS,
    MIME,
    SHEET,
    parse_rows,
    template_bytes,
)
from modules.payroll.use_cases.payroll_identity import save_person_identity

MONTH = "2026-12"
URL = "/api/v1/payroll/arrears/"
MANUAL = "payroll.manage_monthly_salary_adjustments"
DOC = "00SYNTHETIC17"
REASON = "合成核对事由（不得写入通用回执）"
ORIGINAL = "=SUM('合成源表'!A1:B1)"


def row(pid=None, no=None, version=0, **options):
    values = [
        MONTH,
        pid,
        no,
        None,
        version,
        "25.11",
        "(50+0.22)/2",
        ORIGINAL,
        "12.50",
        "25/2",
        None,
        REASON,
    ]
    for name, value in options.items():
        values[HEADERS.index(name)] = value
    return values


def workbook(*rows, base=None):
    book = load_workbook(BytesIO(base if base is not None else template_bytes()))
    for n, values in enumerate(rows, 2):
        for i, value in enumerate(values, 1):
            book[SHEET].cell(n, i).value = value
    with BytesIO() as out:
        book.save(out)
        book.close()
        return out.getvalue()


def file(raw):
    return SimpleUploadedFile("合成核对.xlsx", raw, content_type=MIME)


def send(client, raw, *, key=None, month=MONTH):
    return client.post(
        f"{URL}import?month={month}&idempotency_key={key or uuid4()}", {"file": file(raw)}
    )


def allow(identity):
    _grant(identity)
    return grant_operation(identity[1], PERMISSION)


def doc_keys(settings):
    settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS = {"v1": Fernet.generate_key().decode()}
    settings.PAYROLL_IDENTITY_ACTIVE_KEY = "v1"
    settings.PAYROLL_IDENTITY_LOOKUP_KEY = "synthetic-test-lookup-key-long-enough"


@pytest.mark.django_db
def test_download_upload_roundtrip_preserves_unrelated_values_and_history(
    identity, settings, client
):
    user, operator, company = identity
    _grant(identity)
    manual_grant = grant_operation(operator, MANUAL)
    first, _ = _employee(company, no="000071")
    second, _ = _employee(company, no="NO-071")
    cycle = _cycle()
    for p in (first, second):
        _attendance(p, cycle)
    old = services.save_monthly_adjustment(
        user,
        first.pk,
        **payload(
            approval_ref="合成赔偿批准单",
            amounts={"AM": "0", "AQ": "105.99", "AR": "30", "AS": "12.50", "AT": "-7.25"},
        ),
    )
    manual_grant.delete()
    grant_operation(operator, PERMISSION)
    with pytest.raises(PermissionDenied):
        services.save_monthly_adjustment(user, first.pk, **payload(expected_version=1))
    download = client.get(URL + "template")
    assert download.status_code == 200 and download["Content-Type"] == MIME
    assert download["Cache-Control"] == "private, no-store"
    with BytesIO(download.content) as content:
        book = load_workbook(content, read_only=True)
        assert book.sheetnames == [SHEET, GUIDE]
        assert tuple(c.value for c in book[SHEET][1]) == HEADERS
        assert all(c.value is None for c in book[SHEET][2])
        book.close()
    doc_keys(settings)
    save_person_identity(person_id=second.pk, actor=user, id_number=DOC)
    raw = workbook(
        row(no="000071", version=1),
        row(str(second.pk), "NO-071", 证件号码=DOC),
        base=download.content,
    )
    key = uuid4()
    result = send(client, raw, key=key)
    assert result.status_code == 200, result.json()
    receipt = result.json()
    assert set(receipt) == {"batch_id", "month", "row_count", "source_sha256"}
    assert (
        receipt["row_count"] == 2
        and receipt["month"] == MONTH
        and receipt["source_sha256"] == sha256(raw).hexdigest()
    )
    assert result["Cache-Control"] == "private, no-store"
    batch = PayrollArrearsImport.objects.get()
    a, b = list(batch.lines.select_related("adjustment").order_by("source_row"))
    assert (a.source_row, b.source_row, a.ar_excel_formula) == (2, 3, ORIGINAL)
    saved = a.adjustment
    assert (
        saved.person_id,
        saved.version,
        saved.arrears_formula,
        saved.taxable_arrears_formula,
    ) == (first.pk, 2, "(50+0.22)/2", "25/2")
    assert (saved.standby, saved.severance, saved.deduction, saved.approval_ref) == (
        Decimal("0"),
        Decimal("105.99"),
        Decimal("-7.25"),
        "合成赔偿批准单",
    )
    assert (saved.arrears, saved.taxable_arrears) == (Decimal("25.11"), Decimal("12.50"))
    assert (
        b.adjustment.person_id == second.pk
        and b.adjustment.standby is None
        and b.adjustment.version == 1
    )
    assert MonthlySalaryAdjustment.objects.get(pk=old["id"]).arrears == Decimal("30")
    trial = client.get(
        "/api/v1/payroll/monthly-trial", {"month": MONTH, "employee_no": "000071"}
    ).json()["items"][0]
    assert trial["adjustment"]["amounts"] == {
        "AM": "0.00",
        "AQ": "105.99",
        "AR": "25.11",
        "AS": "12.50",
        "AT": "-7.25",
    }
    assert ORIGINAL not in str(trial)
    assert send(client, raw, key=key).json() == receipt
    assert send(client, raw).status_code == 409  # 换键也不能重新消费同一文件。
    assert send(client, workbook(row(first.pk, version=2)), key=key).status_code == 409
    assert send(client, raw, key=key, month="2027-01").status_code == 409
    assert MonthlyPayrollDraft.objects.get().revision == 3
    public = BusinessOperation.objects.filter(action="payroll.arrears.imported").get().after
    assert set(public) == {"draft_id", "row_count", "audit_log_id"}
    with pytest.raises(DatabaseError), transaction.atomic():
        batch.lines.filter(pk=a.pk).update(ar_excel_formula="=1")
    with pytest.raises(DatabaseError), transaction.atomic():
        PayrollArrearsImport.objects.filter(pk=batch.pk).update(source_sha256="0" * 64)


@pytest.mark.parametrize(
    "grants",
    [
        (),
        ("payroll.view_monthly_salary_trial",),
        ("payroll.view_monthly_salary_trial", MANUAL, "payroll.manage_statutory_imports"),
        (PERMISSION,),
        ("hr.view_people",),
    ],
)
@pytest.mark.django_db
def test_separate_authorization_before_file_access(identity, client, grants):
    for code in grants:
        grant_operation(identity[1], code)
    assert client.get(URL + "template").status_code == 403
    assert send(client, b"not a workbook").status_code == 403
    assert not PayrollArrearsImport.objects.exists()


@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("工资归属月", "2027-01"),
        ("人员ID", 9999999999999999),
        ("员工编号", 71),
        ("证件号码", 12345678901234),
        ("证件号码", "1234****5678"),
        ("证件号码", "123456E10"),
        ("预期调整版本", None),
        ("AR补发金额", "=F4"),
        ("AS已核四则", "=25/2"),
        ("AS补发应报税金额", None),
        ("AS原Excel公式", "25/2"),
    ],
)
def test_cells_are_rejected_without_echoing_source(field, invalid):
    with pytest.raises(HttpError, match="第 2 行") as error:
        parse_rows(workbook(row(1, **{field: invalid})), MONTH)
    assert error.value.status_code == 422 and REASON not in str(error.value)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("case", "status"),
    [
        ("duplicate", 422),
        ("name", 422),
        ("identity-conflict", 422),
        ("out-of-month", 422),
        ("unverified-doc", 422),
        ("stale", 409),
        ("ar-mismatch", 422),
        ("as-mismatch", 422),
        ("missing-checked", 422),
        ("divide-zero", 422),
        ("negative", 422),
        ("precision", 422),
    ],
)
def test_bad_last_row_rolls_back_batch_history_draft_and_audits(
    identity, settings, client, case, status
):
    allow(identity)
    a, _ = _employee(identity[2], no="NO-001")
    b, _ = _employee(identity[2], no="NO-002")
    outsider = Person.objects.create(
        employee_no="NOT-ON-ROSTER", name="名单外合成人员", company=identity[2]
    )
    cycle = _cycle()
    for p in (a, b):
        _attendance(p, cycle)
    doc_keys(settings)
    bad = {
        "duplicate": row(no=a.employee_no),
        "name": row(no=b.name),
        "identity-conflict": row(b.pk, a.employee_no),
        "out-of-month": row(outsider.pk),
        "unverified-doc": row(b.pk, 证件号码=DOC),
        "stale": row(b.pk, version=2),
        "ar-mismatch": row(b.pk, AR已核四则="2+2"),
        "as-mismatch": row(b.pk, AS已核四则="2+2"),
        "missing-checked": row(b.pk, AR已核四则=None),
        "divide-zero": row(b.pk, AS已核四则="1/0"),
        "negative": row(b.pk, AR补发金额="-1", AR已核四则="-1"),
        "precision": row(b.pk, AR补发金额="25.111"),
    }[case]
    response = send(client, workbook(row(a.pk), bad))
    assert response.status_code == status and "第 3 行" in response.json()["detail"]
    assert all(
        value not in response.json()["detail"] for value in (DOC, REASON, ORIGINAL, "25.111")
    )
    assert not MonthlySalaryAdjustment.objects.exists() and not MonthlyPayrollDraft.objects.exists()
    assert (
        not PayrollArrearsImport.objects.exists() and not PayrollArrearsImportLine.objects.exists()
    )
    assert not PayrollSensitiveAuditLog.objects.exists()
    assert not BusinessOperation.objects.filter(
        action__in=("payroll.arrears.imported", "payroll.monthly_adjustment.revised")
    ).exists()


@pytest.mark.parametrize("case", ["empty", "header", "sheet", "dimensions"])
def test_rejects_nonstandard_workbooks(case):
    book = load_workbook(BytesIO(template_bytes()))
    if case == "header":
        book[SHEET]["C1"] = "姓名"
    elif case == "sheet":
        book.create_sheet("其他数据")
    elif case == "dimensions":
        book[SHEET]["A502"] = MONTH
    with BytesIO() as out:
        book.save(out)
        book.close()
        with pytest.raises(HttpError) as exc:
            parse_rows(out.getvalue(), MONTH)
    assert exc.value.status_code == 422


@pytest.mark.django_db
def test_outside_month_and_unknown_do_not_disclose_identity(identity, settings, client):
    allow(identity)
    _cycle()
    outside = Person.objects.create(
        employee_no="OUTSIDE", name="名单外合成人员", company=identity[2]
    )
    # 即使证件核验密钥未配置，两类人都必须先被名单拒绝，不返回证件匹配或密钥错误。
    settings.PAYROLL_IDENTITY_LOOKUP_KEY = ""
    diagnostics = []
    for person_id in (outside.pk, outside.pk + 999999):
        response = send(client, workbook(row(person_id, 证件号码=DOC)))
        assert response.status_code == 422
        diagnostics.append(response.json())
    assert diagnostics[0] == diagnostics[1]
    assert not PayrollArrearsImport.objects.exists()


@pytest.mark.django_db
def test_unsealed_locked_month_and_withdrawn_scope(identity, client):
    _grant(identity)
    own = grant_operation(identity[1], PERMISSION, scope="self")
    assert client.get(URL + "template").status_code == 403
    own.delete()
    grant_operation(identity[1], PERMISSION)
    p, _ = _employee(identity[2])
    raw = workbook(row(p.pk))
    assert send(client, raw).status_code == 409
    draft = MonthlyPayrollDraft.objects.create(cycle=_cycle(), state="LOCKED")
    assert send(client, raw).status_code == 409
    draft.refresh_from_db()
    assert draft.revision == 0 and not PayrollArrearsImport.objects.exists()


@pytest.mark.django_db
def test_real_cli_upload_receipt_and_replay_reauthorize(identity, client, settings):
    settings.MMOS_CLI_INSTANCE_ID = "synthetic-arrears"
    grant = allow(identity)
    p, _ = _employee(identity[2])
    _attendance(p, _cycle())
    raw = workbook(row(p.pk))
    cli = Client()
    _, tokens = pair(cli, client, ["payroll:arrears:template", "payroll:arrears:import"])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    base = "/api/v1/assistant/commands/payroll.arrears."
    assert "payroll:arrears:template" in RESTRICTED_READ_SCOPES
    assert (
        post(
            cli, base + "template/download", {"params": {}, "operation_revision": "1"}, **headers
        ).status_code
        == 200
    )

    def upload():
        return cli.post(
            base + "import/upload",
            {
                "file": file(raw),
                "params_json": json.dumps({"month": MONTH}),
                "idempotency_key": "synthetic-arrears",
                "operation_revision": "1",
            },
            **headers,
        )

    reply = upload()
    assert reply.status_code == 200, reply.json()
    data = reply.json()["data"]
    assert set(data) == {"batch_id", "month", "source_sha256", "row_count"}
    exe = CommandExecution.objects.get(actor=identity[0], command_id="payroll.arrears.import")
    assert exe.result_reference == {"batch_id": data["batch_id"]}
    assert upload().json()["data"] == data and MonthlySalaryAdjustment.objects.count() == 1
    grant.delete()
    assert upload().status_code == 403
    with pytest.raises(PermissionDenied):
        services.cli_upload_command_result(
            identity[0], "payroll.arrears.import", "synthetic-arrears"
        )


@pytest.mark.django_db(transaction=True)
def test_racing_imports_and_one_human_edit_never_overwrite_newer_revision(identity):
    allow(identity)
    grant_operation(identity[1], MANUAL)
    p, _ = _employee(identity[2])
    _attendance(p, _cycle())
    first = workbook(row(p.pk))
    key = uuid4()

    def race(work):
        barrier = Barrier(2)

        def run(fn):
            close_old_connections()
            try:
                user = get_user_model().objects.get(pk=identity[0].pk)
                barrier.wait(10)
                return fn(user)
            except HttpError as exc:
                return exc.status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(run, work))

    def same(u):
        return services.arrears.import_file(
            u, month=MONTH, idempotency_key=key, upload=file(first)
        )["batch_id"]

    a, b = race([same, same])
    assert a == b == PayrollArrearsImport.objects.get().pk
    second = workbook(row(p.pk, version=1))

    def changed(u):
        services.arrears.import_file(u, month=MONTH, idempotency_key=uuid4(), upload=file(second))
        return 200

    def hand(u):
        services.save_monthly_adjustment(u, p.pk, **payload(expected_version=1))
        return 200

    assert sorted(race([changed, hand])) == [200, 409]
    assert (
        MonthlySalaryAdjustment.objects.count() == MonthlyPayrollDraft.objects.get().revision == 2
    )
