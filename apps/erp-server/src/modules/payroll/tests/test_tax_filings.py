"""以封口考勤、真实薪资服务和真实 BIFF8 模板覆盖财务申报流程。"""

from decimal import Decimal as D
from uuid import uuid4

import pytest
import xlrd
from cryptography.fernet import Fernet
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation
from tests.test_monthly_salary_batch2 import MONTH, payload
from tests.test_monthly_salary_trial import identity as identity
from tests.test_payroll_entity_and_close_guards import setup_person

from modules.payroll import models as m
from modules.payroll import services
from modules.payroll.use_cases import tax_filings as filing
from modules.payroll.use_cases.filing_access import COMPENSATION, EXPORT, PREPARE
from modules.payroll.use_cases.filing_read import confirmed_income
from modules.payroll.use_cases.filing_templates import (
    DIRECTORY,
    DOCUMENT_TYPES,
    PROJECTS,
    TEMPLATES,
    is_filing_template,
    render_filing,
)

pytestmark = pytest.mark.django_db
BASE = "/api/v1/payroll/tax-filings"


@pytest.mark.parametrize("kind,width", zip(TEMPLATES, [30, 15, 14, 10], strict=True))
def test_original_form_round_trip(kind, width):
    assert len(DOCUMENT_TYPES) == 13 and all(DOCUMENT_TYPES)
    original = xlrd.open_workbook(str(DIRECTORY / TEMPLATES[kind]), formatting_info=True)
    row = ["000123", "合成测试", DOCUMENT_TYPES[0], "000123456789012345"]
    if kind in PROJECTS:
        row.append(PROJECTS[kind][0])
    row.append(D("10500.75"))
    content = render_filing(kind, [row] * 1350)
    assert is_filing_template(content)
    book = xlrd.open_workbook(file_contents=content, formatting_info=True)
    sheet, notes = book.sheets()
    assert book.sheet_names() == original.sheet_names()
    assert sheet.ncols == width and sheet.nrows == 1351
    assert sheet.row_values(0) == original.sheet_by_index(0).row_values(0)
    assert notes.visibility == 1 and notes.col_values(0) == original.sheet_by_index(1).col_values(0)
    assert sheet.row_values(1350)[:4] == row[:4]
    assert (
        sheet.cell_type(1, 3) == xlrd.XL_CELL_TEXT and sheet.cell_value(1, len(row) - 1) == 10500.75
    )
    if kind == "工资薪金":
        assert sheet.cell_note_map[0, 4].text == original.sheet_by_index(0).cell_note_map[0, 4].text


@pytest.fixture
def person(identity, settings):
    user, person, _ = setup_person(identity, settings)
    settings.PAYROLL_CLOSE_ACTIVE_KEY = "local"
    settings.PAYROLL_CLOSE_ENCRYPTION_KEYS = {"local": Fernet.generate_key().decode()}
    grant_operation(identity[1], PREPARE, scope="all")
    return user, person


def decision(row, compensation=None, kind="工资薪金"):
    return dict(
        month=MONTH,
        person_id=row["person_id"],
        source_digest=row["source_digest"],
        expected_version=row["version"],
        idempotency_key=uuid4(),
        reason="核对原始依据",
        document_type=DOCUMENT_TYPES[0],
        compensation=compensation,
        compensation_entity_id=None,
        compensation_tax_type=None,
        compensation_project="",
        parts=[
            dict(
                entity_id=row["entity_id"],
                tax_type=kind,
                project=PROJECTS[kind][0] if kind in PROJECTS else "",
                amount=str(D(row["au"]) - D(compensation or 0)),
            )
        ],
    )


def request(file):
    return {
        **{k: file[k] for k in ("entity_id", "tax_type", "digest")},
        "idempotency_key": uuid4(),
        "month": MONTH,
    }


def test_export_before_tax_and_prevent_stale_download(
    person, identity, client, django_capture_on_commit_callbacks
):
    user, p = person
    response = client.get(BASE, {"month": MONTH})
    assert response.status_code == 200
    assert b"PASSSYNTH9" not in response.content
    (row,) = response.json()["items"]
    assert row["state"] == "PENDING" and row["can_edit"] and row["document_tail"] == "NTH9"
    args = decision(row)
    with pytest.raises(HttpError, match="证件类型"):
        filing.confirm(user, **{**args, "document_type": ""})
    for _ in range(2):
        result = client.post(BASE + "/confirm", args, content_type="application/json")
        assert result.status_code == 200 and result.json() == {"version": 1}
    assert m.TaxFilingVersion.objects.count() == 1
    (file,) = filing.ledger(user, MONTH)["files"]
    assert file["state"] == "READY" and file["total"] == row["au"]
    args = request(file)
    with django_capture_on_commit_callbacks(execute=True):
        job = filing.request_export(user, **args)
        assert job == filing.request_export(user, **args)
    task = m.TaxFilingExport.objects.get()
    assert task.state == "READY", task.error
    assert task.downloaded_at is None
    assert filing.render_job(job["id"]) is False
    with default_storage.open(task.storage_key, "rb") as stream:
        assert b"PASSSYNTH9" not in stream.read()
    assert client.get(f"{BASE}/exports/{task.pk}/download").status_code == 403
    grant_operation(identity[1], EXPORT, scope="all")
    for _ in range(2):
        response = client.get(f"{BASE}/exports/{task.pk}/download")
        assert response.status_code == 200 and "no-store" in response["Cache-Control"]
        content = b"".join(response.streaming_content)
        sheet = xlrd.open_workbook(file_contents=content).sheet_by_index(0)
        assert sheet.row_values(1)[:10] == [
            p.employee_no,
            p.name,
            DOCUMENT_TYPES[0],
            "PASSSYNTH9",
            float(row["au"]),
            "",
            20,
            "",
            1,
            "",
        ]
    assert filing.ledger(user, MONTH)["files"][0]["state"] == "EXPORTED"
    assert m.PayrollSensitiveAuditLog.objects.filter(action="TAX_FILING_DOWNLOADED").count() == 2
    assert not m.PayrollCloseVersion.objects.exists() and not m.PayslipVersion.objects.exists()
    trial = services.monthly_salary_trial(user, month=MONTH)["items"][0]["columns"]
    assert trial["AV"] is None and trial["BB"] is None
    services.save_monthly_adjustment(user, p.pk, **payload(expected_version=1, reason="依据换版"))
    assert not confirmed_income(MONTH)[p.pk]["valid"]
    assert filing.ledger(user, MONTH)["items"][0]["state"] == "STALE"
    with pytest.raises(HttpError, match="重新生成"):
        filing.download(user, task.pk)


@pytest.mark.parametrize("separate", ["0", "1500", "2000"])
def test_compensation_requires_finance_and_one_matching_part(person, identity, separate):
    user, p = person
    data = payload(expected_version=1, approval_ref="AQ-TEST")
    data["amounts"]["AQ"] = "2000"
    services.save_monthly_adjustment(user, p.pk, **data)
    (row,) = filing.ledger(user, MONTH)["items"]
    assert row["compensation"] is None and not row["can_edit"]
    with pytest.raises(PermissionDenied):
        filing.confirm(user, **decision(row, separate))
    grant_operation(identity[1], COMPENSATION, scope="all")
    for bad in (None, "-1", "2001"):
        with pytest.raises(HttpError):
            filing.confirm(user, **decision(row, bad))
    args = decision(row, separate)
    assert filing.confirm(user, **args) == {"version": 1}
    proof = confirmed_income(MONTH)[p.pk]
    assert proof["valid"] and sum(part["amount"] for part in proof["parts"]) == D(row["au"])
    assert proof["parts"][0]["amount"] == D(row["au"]) - D(separate)
    assert len(proof["parts"]) == (1 if separate == "0" else 2)
    assert len(filing.ledger(user, MONTH)["files"]) == len(proof["parts"])
    with pytest.raises(HttpError):
        filing.confirm(user, **{**args, "reason": "改变同一请求"})


def test_scope_rechecked_for_generation_and_download(person, identity):
    user, _ = person
    grant_operation(identity[1], EXPORT, scope="all")
    (row,) = filing.ledger(user, MONTH)["items"]
    args = decision(row, kind="连续劳务")
    filing.confirm(user, **args)
    (file,) = filing.ledger(user, MONTH)["files"]
    job = filing.request_export(user, **request(file))
    scope = m.PayrollEntityScope.objects.create(user=user, purpose="TAX")
    assert not filing.ledger(user, MONTH)["items"]
    for action in (
        lambda: filing.confirm(user, **args),
        lambda: filing.status(user, job["id"]),
        lambda: filing.download(user, job["id"]),
    ):
        with pytest.raises(PermissionDenied):
            action()
    assert not filing.render_job(job["id"])
    scope.entities.add(row["entity_id"])
    assert filing.status(user, job["id"])["state"] == "FAILED"
    assert not m.TaxFilingExport.objects.get().storage_key


def test_basic_medical_and_supplement_are_checked_but_not_combined(person):
    from tests.test_monthly_salary_batch2 import START

    from modules.payroll.use_cases.filing_ledger import current_group

    user, p = person
    (row,) = filing.ledger(user, MONTH)["items"]
    ent = row["entity_id"]
    filing.confirm(user, **decision(row))
    batch = m.PayrollSocialImportBatch.objects.create(payroll_entity_id=ent, default_month=START)
    for kind, value in [("MEDICAL", "3.15"), ("LARGE_MEDICAL", "1.85")]:
        m.PayrollSocialPaymentDetail.objects.create(
            batch=batch,
            payroll_entity_id=ent,
            person=p,
            fee_month=START,
            import_month=START,
            template_type="CD_7",
            source_filename="synthetic.xls",
            person_name_raw=p.name,
            id_number_digest=p.payroll_identity.id_number_digest,
            insurance_type=kind,
            payer_side="PERSONAL",
            period_start=START,
            period_end=START,
            payable_amount=value,
            dedup_hash=kind,
        )
    (file,) = filing.ledger(user, MONTH)["files"]
    group = current_group(START, ent, "工资薪金", file["digest"])
    (values,) = group.values()
    assert values[6:10] == [D("20.00"), D("3.15"), D("1.00"), None]
    m.PayrollSocialPaymentDetail.objects.filter(batch=batch, insurance_type="LARGE_MEDICAL").update(
        payable_amount="2"
    )
    (blocked,) = filing.ledger(user, MONTH)["files"]
    assert blocked["state"] == "PENDING" and "实缴明细" in blocked["issues"][0]


def test_aggregate_parts_correction_is_versioned_and_scoped(person, identity):
    user, p = person
    grant_operation(identity[1], COMPENSATION, scope="all")
    data = payload(expected_version=1, approval_ref="AQ1")
    data["amounts"]["AQ"] = "2000"
    services.save_monthly_adjustment(user, p.pk, **data)
    (row,) = filing.ledger(user, MONTH)["items"]
    first = decision(row, "0")
    filing.confirm(user, **first)
    (oldfile,) = filing.ledger(user, MONTH)["files"]
    oldjob = filing.request_export(user, **request(oldfile))
    other = m.PayrollEntity.objects.create(name="合成乙", code="SYN-002")
    args = decision(filing.ledger(user, MONTH)["items"][0], "1500")
    args["parts"][0]["amount"] = str(D(args["parts"][0]["amount"]) - 100)
    part = dict(
        entity_id=other.pk, tax_type="连续劳务", project=PROJECTS["非连续劳务"][0], amount="100.00"
    )
    args["parts"].append(part)
    with pytest.raises(HttpError, match="所得项目"):
        filing.confirm(user, **args)
    part["project"] = PROJECTS["连续劳务"][0]
    with pytest.raises(HttpError, match="扣减分项"):
        filing.confirm(user, **args)
    args.update(compensation_entity_id=row["entity_id"], compensation_tax_type="工资薪金")
    with pytest.raises(HttpError, match="合计"):
        filing.confirm(user, **{**args, "compensation": "1400.00"})
    with pytest.raises(HttpError, match="重复"):
        filing.confirm(user, **{**args, "parts": [*args["parts"], part]})
    assert filing.confirm(user, **args) == {"version": 2}
    assert not filing.render_job(oldjob["id"])
    assert filing.status(user, oldjob["id"])["state"] == "FAILED"
    versions = m.TaxFilingVersion.objects.filter(person_id=p.pk).order_by("version")
    assert list(versions.values_list("compensation", flat=True)) == [0, 1500]
    history = filing.ledger(user, MONTH)["items"][0]["history"]
    assert [(r["version"], r["compensation"], r["confirmed_by_id"]) for r in history] == [
        (2, "1500.00", user.pk),
        (1, "0.00", user.pk),
    ]
    assert sum(D(f["total"]) for f in filing.ledger(user, MONTH)["files"]) == D(row["au"])
    scope = m.PayrollEntityScope.objects.create(user=user, purpose="TAX")
    scope.entities.add(other)
    visible = filing.ledger(user, MONTH)
    assert not visible["items"]
    assert [f["tax_type"] for f in visible["files"]] == ["连续劳务"]
    with pytest.raises(PermissionDenied):
        filing.confirm(user, **args)


def test_sensitive_cli_approval_and_entity_command(person):
    from django.core.management import call_command
    from django.core.management.base import CommandError

    from modules.payroll import cli_filings as cli

    user, _ = person
    (row,) = filing.ledger(user, MONTH)["items"]
    args = decision(row)
    cmd = "payroll.tax-filings.confirm"
    token = args["idempotency_key"]
    plan = cli.cli_sensitive_preview(user, cmd, args)
    assert plan.impact["parts"] == 1 and "au" not in plan.impact
    ref, result = cli.cli_sensitive_execute(user, cmd, args, key=token, prepared=None)
    assert result == cli.cli_sensitive_result(user, cmd, ref)
    admin = type(user).objects.create(username="synthetic-operator", is_superuser=True)
    options = dict(user_id=user.pk, purpose="TAX", reason="合成授权核对")
    with pytest.raises(CommandError):
        call_command("set_payroll_entity_scope", actor_id=user.pk, deny_all=True, **options)
    call_command("set_payroll_entity_scope", actor_id=admin.pk, deny_all=True, **options)
    assert not filing.ledger(user, MONTH)["items"]
    with pytest.raises(PermissionDenied):
        cli.cli_sensitive_result(user, cmd, ref)
    call_command(
        "set_payroll_entity_scope", actor_id=admin.pk, entity_id=[row["entity_id"]], **options
    )
    assert cli.cli_sensitive_result(user, cmd, ref) == result
    assert m.PayrollSensitiveAuditLog.objects.filter(action="PAYROLL_ENTITY_SCOPE").count() == 2


def test_storage_retry_is_bounded_and_keeps_private_failure_out_of_logs(person, monkeypatch):
    user, _ = person
    filing.confirm(user, **decision(filing.ledger(user, MONTH)["items"][0]))
    job = filing.request_export(user, **request(filing.ledger(user, MONTH)["files"][0]))

    def fail(*args, **kwargs):
        raise OSError("private-storage-path")

    monkeypatch.setattr(default_storage, "save", fail)
    assert [filing.render_job(job["id"]) for _ in range(4)] == [True, True, False, False]
    persisted = m.TaxFilingExport.objects.get()
    assert persisted.attempts == 3 and persisted.state == "FAILED" and not persisted.storage_key
    assert "private-storage-path" not in filing.status(user, persisted.pk)["error"]
    assert m.PayrollSensitiveAuditLog.objects.filter(action="TAX_FILING_FAILED").count() == 3


def test_all_four_tax_filing_types_export_and_download_without_close_keys(
    person, identity, client, settings, django_capture_on_commit_callbacks
):
    from cryptography.fernet import InvalidToken

    user, p = person
    grant_operation(identity[1], COMPENSATION, scope="all")
    grant_operation(identity[1], EXPORT, scope="all")

    # 模拟测试站场景：已配置薪资证件密钥，尚未配置月薪归档专用密钥环
    settings.PAYROLL_CLOSE_ENCRYPTION_KEYS = {}
    settings.PAYROLL_CLOSE_ACTIVE_KEY = ""

    data = payload(expected_version=1, approval_ref="AQ-FOUR-TYPES")
    data["amounts"]["AQ"] = "2000"
    services.save_monthly_adjustment(user, p.pk, **data)
    (row,) = filing.ledger(user, MONTH)["items"]
    au = D(row["au"])
    args = decision(row, compensation="1500.00")
    args["compensation_entity_id"] = row["entity_id"]
    args["compensation_tax_type"] = "工资薪金"
    args["parts"] = [
        dict(
            entity_id=row["entity_id"],
            tax_type="工资薪金",
            project="",
            amount=str(au - D("2500.00")),
        ),
        dict(
            entity_id=row["entity_id"],
            tax_type="连续劳务",
            project=PROJECTS["连续劳务"][0],
            amount="600.00",
        ),
        dict(
            entity_id=row["entity_id"],
            tax_type="非连续劳务",
            project=PROJECTS["非连续劳务"][0],
            amount="400.00",
        ),
    ]
    assert filing.confirm(user, **args) == {"version": 1}

    files = {f["tax_type"]: f for f in filing.ledger(user, MONTH)["files"]}
    expected_widths = {
        "工资薪金": 30,
        "连续劳务": 15,
        "非连续劳务": 14,
        "一次性补偿": 10,
    }
    assert set(files) == set(expected_widths)

    raw_identity_cipher = Fernet(
        settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS[settings.PAYROLL_IDENTITY_ACTIVE_KEY]
    )
    job_ids = {}
    for kind, width in expected_widths.items():
        with django_capture_on_commit_callbacks(execute=True):
            res = client.post(
                BASE + "/exports",
                {
                    **{k: files[kind][k] for k in ("entity_id", "tax_type", "digest")},
                    "idempotency_key": str(uuid4()),
                    "month": MONTH,
                },
                content_type="application/json",
            )
        assert res.status_code == 200, (kind, res.content)
        job_id = res.json()["id"]
        job_ids[kind] = job_id
        task = m.TaxFilingExport.objects.get(pk=job_id)
        assert task.state == "READY", (kind, task.error)
        assert task.key_version == f"identity:{settings.PAYROLL_IDENTITY_ACTIVE_KEY}"
        with default_storage.open(task.storage_key, "rb") as stream:
            ciphertext = stream.read()
        assert b"PASSSYNTH9" not in ciphertext
        assert not ciphertext.startswith(bytes.fromhex("d0cf11e0a1b11ae1"))
        with pytest.raises(InvalidToken):
            raw_identity_cipher.decrypt(ciphertext)

        dl = client.get(f"{BASE}/exports/{job_id}/download")
        assert dl.status_code == 200, (kind, dl.status_code)
        content = b"".join(dl.streaming_content)
        assert is_filing_template(content)
        book = xlrd.open_workbook(file_contents=content, formatting_info=True)
        sheet, notes = book.sheets()
        assert sheet.ncols == width and sheet.nrows == 2
        assert notes.visibility == 1
        assert sheet.row_values(1)[:4] == [p.employee_no, p.name, DOCUMENT_TYPES[0], "PASSSYNTH9"]

    # 后续补配归档密钥环：历史 identity:* 文件仍可正常解密下载，新生成自动切回归档密钥环
    settings.PAYROLL_CLOSE_ENCRYPTION_KEYS = {"close-v1": Fernet.generate_key().decode()}
    settings.PAYROLL_CLOSE_ACTIVE_KEY = "close-v1"
    re_dl = client.get(f"{BASE}/exports/{job_ids['工资薪金']}/download")
    assert re_dl.status_code == 200
    assert is_filing_template(b"".join(re_dl.streaming_content))

    with django_capture_on_commit_callbacks(execute=True):
        new_job = filing.request_export(user, **request(files["一次性补偿"]))
    persisted = m.TaxFilingExport.objects.get(pk=new_job["id"])
    assert persisted.state == "READY" and persisted.key_version == "close-v1"


def test_cipher_whitespace_single_key_and_fail_closed_guards(
    person, identity, settings, django_capture_on_commit_callbacks
):
    user, _ = person
    grant_operation(identity[1], EXPORT, scope="all")
    (row,) = filing.ledger(user, MONTH)["items"]
    filing.confirm(user, **decision(row))
    (file,) = filing.ledger(user, MONTH)["files"]

    # 1) 归档密钥与版本名含首尾空白时可自动清洗并成功加解密
    key1 = Fernet.generate_key().decode()
    settings.PAYROLL_CLOSE_ENCRYPTION_KEYS = {"v1": f"  {key1}\n"}
    settings.PAYROLL_CLOSE_ACTIVE_KEY = " v1 "
    with django_capture_on_commit_callbacks(execute=True):
        job1 = filing.request_export(user, **request(file))
    task1 = m.TaxFilingExport.objects.get(pk=job1["id"])
    assert task1.state == "READY" and task1.key_version == "v1"
    with filing.download(user, task1.pk).file_to_stream:
        pass

    # 2) 单密钥环未填 ACTIVE_KEY 时确定性选择唯一密钥版本
    settings.PAYROLL_CLOSE_ENCRYPTION_KEYS = {"sole": key1}
    settings.PAYROLL_CLOSE_ACTIVE_KEY = ""
    with django_capture_on_commit_callbacks(execute=True):
        job2 = filing.request_export(user, **request(file))
    task2 = m.TaxFilingExport.objects.get(pk=job2["id"])
    assert task2.state == "READY" and task2.key_version == "sole"

    # 3) 多密钥环缺少 ACTIVE_KEY：严格 fail-closed（绝不猜测）
    settings.PAYROLL_CLOSE_ENCRYPTION_KEYS = {"k1": key1, "k2": Fernet.generate_key().decode()}
    settings.PAYROLL_CLOSE_ACTIVE_KEY = ""
    with pytest.raises(HttpError) as exc:
        filing.request_export(user, **request(file))
    assert exc.value.status_code == 503

    # 4) 显式配置了非法归档密钥或保留命名空间前缀：严格 fail-closed，不静默回退掩盖错误配置
    settings.PAYROLL_CLOSE_ENCRYPTION_KEYS = {"bad": "not-a-valid-fernet-key"}
    settings.PAYROLL_CLOSE_ACTIVE_KEY = "bad"
    with pytest.raises(HttpError) as exc:
        filing.request_export(user, **request(file))
    assert exc.value.status_code == 503

    settings.PAYROLL_CLOSE_ENCRYPTION_KEYS = {"identity:v1": key1}
    settings.PAYROLL_CLOSE_ACTIVE_KEY = "identity:v1"
    with pytest.raises(HttpError) as exc:
        filing.request_export(user, **request(file))
    assert exc.value.status_code == 503

    # 5) Worker 侧缺少两套密钥时任务必须 fail-closed，绝不回退到 DJANGO_SECRET_KEY
    settings.PAYROLL_CLOSE_ENCRYPTION_KEYS = {"v1": key1}
    settings.PAYROLL_CLOSE_ACTIVE_KEY = "v1"
    queued = filing.request_export(user, **request(file))
    settings.PAYROLL_CLOSE_ENCRYPTION_KEYS = {}
    settings.PAYROLL_CLOSE_ACTIVE_KEY = ""
    settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS = {}
    settings.PAYROLL_IDENTITY_ACTIVE_KEY = ""
    assert filing.render_job(queued["id"]) is False
    failed = m.TaxFilingExport.objects.get(pk=queued["id"])
    assert failed.state == "FAILED" and failed.error == "无法加密或保存申报文件"
    assert not failed.storage_key
