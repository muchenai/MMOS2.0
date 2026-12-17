"""纯合成快照检查文件内容；不使用员工资料、联网字体或真实财务样板。"""

from io import BytesIO
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from ninja.errors import HttpError
from openpyxl import load_workbook
from PIL import Image
from pypdf import PdfReader

from modules.payroll.use_cases import payslip_files as files
from modules.payroll.use_cases import payslip_projection as projection
from modules.payroll.use_cases import payslip_settlement as settlement


def fake_row(pid=1, *, tax="工资薪金"):
    cols = {k: None for k, _ in [f for _, fields in projection.GROUPS for f in fields]}
    cols.update(
        A="内部备注不可见",
        B="82",
        C=f"SYN-{pid}",
        D="内部招聘码",
        E="合成甲",
        F="测试主体",
        G="全职",
        H="测试部",
        I="工程师",
        J=tax,
        L="21",
        M="20",
        O="20",
        R="无",
        S="2027-01-01",
        T="10",
        U="99999",
        V="80",
        X="120",
        AA="100.00",
        AB="0.00",
        AF="0",
        AK="",
        AM=None,
        AR="-0.00",
        AS="12.50",
        AT="-2.50",
        AU="110.00",
        AV="1.00",
        AW="2",
        AX="3",
        AY="4",
        AZ="0",
        BA="10.00",
        BB="87.50",
        BC="0000000000008888",
        BE="0SYNTHDOC001",
        BF="00000000001",
    )
    return {
        "person_id": pid,
        "employee_no": f"SYN-{pid}",
        "name": "合成甲",
        "department": "测试部",
        "employment_status": "LEFT" if pid == 1 else "EMPLOYED",
        "work_location": "测试地点",
        "columns": cols,
        "bank_last4": "0088",
        "bank_name": "合成银行",
        "branch_name": "测试支行",
        "employer_cost": "不得展示",
        "source_refs": {"secret": "内部依据"},
        "settlement_allocations": {
            "BANK": [{"entity_id": 8, "entity_name": "同名/主体", "columns": {"BB": "87.50"}}],
            "TAX": [
                {
                    "entity_id": 19,
                    "entity_name": "报税主体",
                    "tax_type": tax,
                    "columns": {k: cols[k] for k in ("AU", "AV", "AW", "AX", "AY", "AZ", "BA")},
                }
            ],
        },
    }


def fake_slip(row):
    groups, _ = projection.project(row)
    return SimpleNamespace(
        person_id=row["person_id"],
        month="2027-01",
        version=2,
        employee_reason="已重新核准：报税、代缴与实发",
        employee_groups=groups,
    )


def config(kind, layout):
    fields = (
        ["employee_no", "name", "bank_number", "bank_name", "branch_name", "BB"]
        if kind == "BANK"
        else [
            "employee_no",
            "entity_name",
            "tax_type",
            "document_number",
            "AU",
            "AV",
            "AW",
            "AX",
            "AY",
            "AZ",
        ]
    )
    return {
        "approval_ref": "仅合成测试",
        "layout": layout,
        "fields": [{"key": k, "title": k} for k in fields],
    }


def test_ten_groups_are_allowlisted_and_empty_details_do_not_leak():
    r = fake_row()
    groups, difference = projection.project(r)
    keys = {i["key"] for g in groups for i in g["items"]}
    assert difference == "12.5" and keys.isdisjoint(
        {"A", "B", "D", "AS", "BE", "BF", "U", "V", "R", "S", "T", "AB", "AR", "AZ"}
    )
    assert {g["title"] for g in groups}.isdisjoint({"浮动薪资", "补贴", "变动信息"})
    assert "0088" in str(groups) and all(
        x not in str(groups)
        for x in (r["columns"]["BC"], r["columns"]["BE"], r["columns"]["BF"], "内部", "不得展示")
    )
    r["columns"].update(R="晋升", AF="10", AK="5")
    all_groups, _ = projection.project(r)
    assert [g["title"] for g in all_groups] == [title for title, _ in projection.GROUPS]
    assert next(i["value"] for g in all_groups for i in g["items"] if i["key"] == "U") == "99999"
    assert projection.number_text("-0.00000001") == "-0.00000001"


def test_real_chinese_png_pdf_and_zip_with_individual_files_and_safe_excel():
    first, second = fake_row(), fake_row(2)
    first["name"] = "=测试公式"
    slips = [fake_slip(row) for row in (first, second)]
    png = files.slip_file(slips[0], "PNG")
    image = Image.open(BytesIO(png))
    assert image.format == "PNG" and image.width > 800
    assert image.getextrema()[0] < 100
    pdf = PdfReader(BytesIO(files.slip_file(slips[0], "PDF")))
    # 员工 PDF 真正嵌入了与 PNG 相同的可见字形，而非只有签名/扩展名的占位文件。
    embedded = pdf.pages[0].images[0].image
    assert embedded.convert("L").tobytes() == image.tobytes()
    job = SimpleNamespace(kind="ZIP", file_format="PNG", month="2027-01", pk=7)
    _, data = files.employee_files(job, slips)
    with ZipFile(BytesIO(data)) as z:
        assert set(z.namelist()) == {"工资条/1-V2.png", "工资条/2-V2.png", "工资条汇总.xlsx"}
        assert z.read("工资条/1-V2.png") == png
        ws = load_workbook(BytesIO(z.read("工资条汇总.xlsx"))).active
        headers = [cell.value for cell in ws[1]]
        for forbidden in ("补发应报税", "身份证号", "手机号", "内部备注"):
            assert forbidden not in headers
        assert ws.cell(2, headers.index("姓名") + 1).data_type == "s"
        assert ws.cell(2, headers.index("实发工资") + 1).value == 87.5
        assert ws.cell(2, headers.index("银行卡尾号") + 1).value == "0088"


def test_missing_local_font_fails_closed(settings):
    settings.PAYROLL_PAYSLIP_FONT_PATH = "/not/a/font/does-not-exist.otf"
    with pytest.raises(files.FileUnavailable, match="FONT_UNAVAILABLE"):
        files.slip_file(fake_slip(fake_row()), "PDF")


@pytest.mark.parametrize("kind", ["BANK", "TAX"])
@pytest.mark.parametrize("layout", ["FILES", "SHEETS"])
def test_formal_workbooks_partition_locked_company_and_tax_class_without_losing_text(kind, layout):
    a, b, c = fake_row(), fake_row(2, tax="连续劳务"), fake_row(3, tax="非连续劳务")
    a["settlement_allocations"]["BANK"] = [
        {"entity_id": eid, "entity_name": "同名/主体", "columns": {"BB": amount}}
        for eid, amount in [(8, "50"), (9, "37.50")]
    ]
    rows = [a, b, c]
    identities = {
        r["person_id"]: {"bank_number": "00000000000012345678", "document_number": "00SYN-PASSPORT"}
        for r in rows
    }
    filename, data = settlement.settlement_file(
        {"rows": rows, "month": "2027-01", "version": 1}, kind, config(kind, layout), identities
    )
    if layout == "FILES":
        assert filename.endswith(".zip")
        with ZipFile(BytesIO(data)) as z:
            sheets = [load_workbook(BytesIO(z.read(n))).active for n in z.namelist()]
    else:
        assert filename.endswith(".xlsx")
        sheets = list(load_workbook(BytesIO(data)).worksheets)
    assert len(sheets) == (2 if kind == "BANK" else 3)
    assert sum(s.max_row - 1 for s in sheets) == (4 if kind == "BANK" else 3)
    if kind == "BANK":
        assert all(
            s.cell(2, 3).value == "00000000000012345678" and s.cell(2, 3).data_type == "s"
            for s in sheets
        )
        assert sum(r[5].value for s in sheets for r in list(s.rows)[1:]) == 262.5
    else:
        assert {s.cell(2, 3).value for s in sheets} == {"工资薪金", "连续劳务", "非连续劳务"}
        assert all(
            s.cell(2, 2).value == "报税主体" and s.cell(2, 4).value == "00SYN-PASSPORT"
            for s in sheets
        )


def test_formal_export_blocks_absent_config_and_mismatched_allocations(settings):
    settings.PAYROLL_FINAL_EXPORT_CONFIG = {}
    with pytest.raises(HttpError, match="核准配置"):
        settlement.configuration("BANK")
    cfg = config("TAX", "SHEETS")
    settings.PAYROLL_FINAL_EXPORT_CONFIG = {"TAX": {**cfg, "fields": cfg["fields"][:-1]}}
    with pytest.raises(HttpError, match="核准配置"):
        settlement.configuration("TAX")
    r = fake_row()
    r["settlement_allocations"]["TAX"][0]["columns"]["AU"] = "109.99"
    with pytest.raises(files.FileUnavailable, match="UNBALANCED_ALLOCATION"):
        settlement.settlement_file(
            {"rows": [r], "month": "2027-01", "version": 1},
            "TAX",
            cfg,
            {1: {"document_number": "SYN"}},
        )
    r.pop("settlement_allocations")
    with pytest.raises(files.FileUnavailable, match="MISSING_ALLOCATION"):
        settlement.settlement_file({"rows": [r], "month": "2027-01", "version": 1}, "TAX", cfg, {})
