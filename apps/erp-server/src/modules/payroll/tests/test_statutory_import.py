"""全部人员、主体 ID 与明细均为合成数据；可独立运行，不需要 Django、数据库或网络。"""

from dataclasses import asdict, replace
from datetime import date, datetime
from decimal import Decimal, localcontext
from io import BytesIO
from pathlib import Path
from unittest import TestCase
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook

from modules.payroll.use_cases.statutory_import import (
    ImportProblem,
    PreviewTotals,
    StatutoryCandidate,
    StatutoryFile,
    StatutoryRules,
    precheck_statutory_import,
)
from modules.payroll.use_cases.statutory_import_workbooks import MAX_FILE_BYTES, MAX_ROWS, Template

MONTH = date(2026, 12, 1)
PREVIOUS = date(2026, 11, 1)
RULES = StatutoryRules(
    chongqing_entity_ids=frozenset({10, 11}),
    weiming_entity_id=20,
    chengdu_entity_id=30,
    chongqing_active_statuses=frozenset({"正常"}),
    chengdu_active_statuses=frozenset({"合成在缴"}),
)
DOC = "TST-PASS-01"
NAME = "合成员甲"
FIXTURES = Path(__file__).parent / "fixtures" / "statutory_import"
D = Decimal


def candidate(**changes):
    return replace(
        StatutoryCandidate(
            person_id=1,
            employee_no="MCE-T001",
            name=NAME,
            document_number=DOC,
            month=MONTH,
            on_payroll=True,
            tax_entity_id=20,
            tax_type="工资薪金",
            taxable_wage=D("1234.50"),
            fund_entity_id=10,
        ),
        **changes,
    )


def check(files, people=(), *, rules=RULES):
    return precheck_statutory_import(month=MONTH, files=files, candidates=people, rules=rules)


def binary(name, entity_id=10):
    return StatutoryFile(filename=name, content=(FIXTURES / name).read_bytes(), entity_id=entity_id)


def pack(book, entity):
    stream = BytesIO()
    book.save(stream)
    return StatutoryFile(filename="合成.xlsx", content=stream.getvalue(), entity_id=entity)


def tax_sheet(sheet, kind, *, rows, gross_column=None):
    # 除原文实证列外，使用无业务含义的合成列名；不冒充官方完整税表表头。
    title, width, tax_column, tax_label = {
        "B1": ("正常工资明细表", 35, 33, "应补（退）税额"),
        "B2": ("劳务报酬（一般劳务、其他劳务）", 11, 9, "应（补）退税额"),
        "B3": ("Sheet1", 17, 15, "应补（退）税额"),
    }[kind]
    gross_column = gross_column or (5 if kind == "B3" else 4)
    project_column = 4 if kind == "B3" else 5
    sheet.title = title
    sheet.cell(1, 1, "合成工资申报单")
    header = 4 if kind == "B1" else 3
    if kind == "B1":
        sheet.merge_cells(start_row=3, start_column=1, end_row=3, end_column=width)
        sheet.cell(3, 1, "合成分组")
    for i in range(1, width + 1):
        sheet.cell(header, i, f"合成列{i}")
    sheet.cell(header, 2).value = "姓名"
    sheet.cell(header, tax_column).value = tax_label
    sheet.cell(header, 4 if kind == "B1" else gross_column).value = (
        "证件号码" if kind == "B1" else "劳务报酬"
    )
    if kind != "B1":
        sheet.cell(header, project_column).value = "所得项目"
    for n, values in enumerate(rows, header + 1):
        if values is not None:
            name, doc_or_wage, tax = values
            if kind != "B1":
                sheet.cell(
                    n, project_column, "其他连续劳务报酬" if kind == "B3" else "一般劳务报酬所得"
                )
            for col, value in [
                (2, name),
                (4 if kind == "B1" else gross_column, doc_or_wage),
                (tax_column, tax),
            ]:
                sheet.cell(n, col, value)
            # 税额只许从对应的 AG/I/O 取，不许读邻列正数。
            sheet.cell(n, width, 999)
    return sheet


def tax_file(kind, *, rows=None, entity=20, gross_column=None, mutate=None):
    book = Workbook()
    if rows is None:
        rows = [(NAME, DOC if kind == "B1" else "1,234.50", "18.37")]
    sheet = tax_sheet(book.active, kind, rows=rows, gross_column=gross_column)
    if mutate:
        mutate(sheet)
    return pack(book, entity)


CD_HEADERS = (
    "单位客户号",
    "单位名称",
    "个人客户号",
    "缴存人姓名",
    "缴存人证件类型",
    "缴存人证件号码",
    "缴存人手机号码",
    "缴存状态",
    "缴至年月",
    "应缴年月",
    "申报的缴存基数",
    "核定的缴存基数",
    "单位缴存比例（%）",
    "个人缴存比例（%）",
    "单位月缴存额",
    "个人月缴存额",
    "月缴存额合计",
    "设立日期",
)


def chengdu(
    *,
    month="2026-12",
    name=NAME,
    doc=DOC,
    status="合成在缴",
    amounts=("45.02", "5.01", "50.03"),
    mutate=None,
):
    book = Workbook()
    sheet = book.active
    sheet.title = "缴存人信息列表"
    sheet.append(["缴存人信息列表（合成）"])
    sheet.append(CD_HEADERS)
    sheet.append(
        [
            None,
            "合成成都单位",
            None,
            name,
            None,
            doc,
            None,
            status,
            "202611",
            month,
            None,
            None,
            None,
            None,
            *amounts,
        ]
    )
    if mutate:
        mutate(sheet)
    return pack(book, 30)


class TaxPrecheckTests(TestCase):
    def test_a_reads_real_biff8_ay_refund_dash_and_full_text_ids(self):
        source = binary("tax_a.xls")
        self.assertEqual(source.content[:8], bytes.fromhex("d0cf11e0a1b11ae1"))
        people = [
            candidate(tax_entity_id=10),
            candidate(
                person_id=2,
                name="合成员乙",
                document_number="00000123",
                employee_no="MCE-T002",
                tax_entity_id=10,
            ),
        ]
        result = check([source], people)
        self.assertTrue(result.clear)
        (file,) = result.files
        self.assertEqual(file.template, Template.TAX_A)
        self.assertEqual(
            [(r.number, r.person_id, r.tax) for r in file.rows],
            [(9, 1, D("-12.35")), (10, 2, D("0.00"))],
        )
        self.assertEqual(result.totals.tax, D("-12.35"))
        self.assertEqual(check([source], people), result)

    def test_a_requires_number_row_and_only_discards_verified_tail(self):
        cases = {
            "tax_a_footer_conflict.xls": "tax_a_footer_unconfirmed",
            "tax_a_number_conflict.xls": "column_number_row_mismatch",
        }
        for name, code in cases.items():
            with self.subTest(name=name):
                (f,) = check([binary(name)]).files
                self.assertEqual(f.issue, code)
                self.assertFalse(f.rows)

    def test_b1_reads_ag_after_double_header_and_skips_only_empty_rows(self):
        source = tax_file(
            "B1", rows=[(NAME, "00000123", 8.61), None, ("合成员乙", "TST-PASS-02", 0)]
        )
        result = check(
            [source],
            [
                candidate(document_number="00000123"),
                candidate(
                    person_id=2,
                    name="合成员乙",
                    document_number="TST-PASS-02",
                    employee_no="MCE-T002",
                ),
            ],
        )
        self.assertTrue(result.clear)
        (file,) = result.files
        self.assertEqual(file.template, Template.TAX_B1)
        self.assertEqual([(r.number, r.tax) for r in file.rows], [(5, D("8.61")), (7, D("0.00"))])

    def test_b1_never_binds_by_name_or_unverified_document(self):
        cases = [
            ("different", DOC, "name_mismatch"),
            (NAME, "NO-TST-MATCH", "person_not_found"),
            (NAME, 999999990000000001, "invalid_document"),
            (NAME, 123, "invalid_document"),
            (NAME, "9.99999E+17", "invalid_document"),
            (NAME, "1E+17", "invalid_document"),
            (NAME, "****1234", "invalid_document"),
            (NAME, "", "invalid_document"),
            (NAME, "#N/A", "invalid_document"),
            (NAME, '="00000123"', "invalid_document"),
        ]
        for name, doc, code in cases:
            with self.subTest(code=code):
                result = check([tax_file("B1", rows=[(name, doc, 1)])], [candidate()])
                row = result.files[0].rows[0]
                self.assertEqual(row.issue, code)
                self.assertIsNone(row.person_id)
                self.assertEqual(result.totals.tax, 0)

    def test_tax_amounts_cannot_be_guessed_or_silently_rounded(self):
        for invalid in [
            None,
            "-",
            True,
            "NaN",
            "#N/A",
            "1E+9",
            "100.001",
            "10,0.10",
            "=1+2",
            "9999999999999",
        ]:
            with self.subTest(invalid=invalid):
                result = check([tax_file("B1", rows=[(NAME, DOC, invalid)])], [candidate()])
                self.assertEqual(result.files[0].rows[0].issue, "invalid_amount")
        result = check([tax_file("B1", rows=[(NAME, DOC, "-1,234.200")])], [candidate()])
        self.assertEqual(result.totals.tax, D("-1234.20"))

    def test_b2_and_b3_match_only_current_roster_subject_type_name_and_au(self):
        for k, right, wrong, col in [
            ("B2", "非连续劳务", "连续劳务", 4),
            ("B3", "连续劳务", "非连续劳务", 5),
        ]:
            with self.subTest(kind=k):
                people = [
                    candidate(person_id=1, tax_type=right),
                    candidate(person_id=2, month=PREVIOUS, tax_type=right),
                    candidate(person_id=3, tax_entity_id=10, tax_type=right),
                    candidate(person_id=4, document_number="TST-OTHER-04", tax_type=wrong),
                    candidate(person_id=5, tax_type=right, on_payroll=False),
                ]
                result = check([tax_file(k, gross_column=col)], people)
                file = result.files[0]
                self.assertTrue(result.clear)
                self.assertEqual(file.template, f"TAX_{k}")
                self.assertEqual((file.rows[0].person_id, file.rows[0].tax), (1, D("18.37")))
                for wrong_person in people[1:]:
                    with self.subTest(person_id=wrong_person.person_id):
                        blocked = (
                            check([tax_file(k, gross_column=col)], [wrong_person]).files[0].rows[0]
                        )
                        self.assertEqual(blocked.issue, "person_not_found")
                        self.assertFalse(blocked.candidates)
                self.assertEqual(
                    check([tax_file(k, entity=10)], people).files[0].issue, "entity_mismatch"
                )

    def test_b2_and_b3_block_same_name_before_narrowing_on_amount(self):
        for kind, tax_type in [("B2", "非连续劳务"), ("B3", "连续劳务")]:
            one = candidate(tax_type=tax_type)
            other = replace(
                one,
                person_id=2,
                employee_no="MCE-T002",
                document_number="00001234",
                taxable_wage=D("3210.50"),
            )
            for second in (other, replace(other, taxable_wage=one.taxable_wage)):
                with self.subTest(kind=kind, same_au=second.taxable_wage == one.taxable_wage):
                    result = check([tax_file(kind)], [one, second, replace(one, tax_entity_id=10)])
                    row = result.files[0].rows[0]
                    self.assertEqual(row.issue, "ambiguous_person")
                    self.assertIsNone(row.tax)
                    self.assertEqual(row.candidate_count, 2)
                    self.assertEqual(
                        [h.employee_no for h in row.candidates], ["MCE-T001", "MCE-T002"]
                    )
                    self.assertEqual([h.document_tail for h in row.candidates], ["S-01", "1234"])
                    self.assertEqual(result.totals.tax, 0)
                    self.assertNotIn(DOC, str(asdict(result)))
                    self.assertNotIn("00001234", str(asdict(result)))

    def test_only_complete_unambiguous_labor_candidate_can_match(self):
        for kind, tax_type in [("B2", "非连续劳务"), ("B3", "连续劳务")]:
            cases = [
                (candidate(tax_type=tax_type, taxable_wage=D("1234.51")), "taxable_wage_mismatch"),
                (candidate(tax_type=tax_type, taxable_wage=None), "taxable_wage_mismatch"),
                (candidate(tax_type=tax_type, taxable_wage=D("NaN")), "taxable_wage_mismatch"),
                (candidate(tax_type="LABOR_REMUNERATION"), "tax_type_unconfirmed"),
                (candidate(tax_type=tax_type, employee_no=""), "candidate_identity_incomplete"),
                (candidate(tax_type=tax_type, person_id=0), "candidate_identity_incomplete"),
            ]
            for person, code in cases:
                with self.subTest(kind=kind, code=code):
                    row = check([tax_file(kind)], [person]).files[0].rows[0]
                    self.assertEqual(row.issue, code)
                    self.assertIsNone(row.person_id)

    def test_fixed_headers_positions_width_sheet_and_unique_gross_column(self):
        mutations = [
            ("B1", lambda s: setattr(s["D4"], "value", "其他号码"), "header_mismatch"),
            ("B2", lambda s: setattr(s["D3"], "value", "收入"), "remuneration_header_unconfirmed"),
            (
                "B3",
                lambda s: setattr(s["C3"], "value", "劳务报酬"),
                "remuneration_header_unconfirmed",
            ),
            ("B3", lambda s: setattr(s["N3"], "value", "应补（退）税额"), "header_mismatch"),
            ("B2", lambda s: setattr(s["L3"], "value", "意外列"), "header_mismatch"),
            ("B2", lambda s: setattr(s["M4"], "value", "额外数据"), "unexpected_column"),
            ("B3", lambda s: setattr(s, "title", "不是指定表"), "unknown_template"),
        ]
        for kind, mutation, code in mutations:
            with self.subTest(kind=kind, code=code):
                self.assertEqual(check([tax_file(kind, mutate=mutation)]).files[0].issue, code)

    def test_tax_slips_across_types_or_entities_need_manual_resolution(self):
        people = [
            candidate(tax_type="工资薪金"),
            candidate(tax_type="非连续劳务"),
            candidate(tax_entity_id=10),
            candidate(
                person_id=2,
                name="合成员乙",
                document_number="00000123",
                tax_entity_id=10,
                employee_no="MCE-T002",
            ),
        ]
        result = check([tax_file("B1"), tax_file("B2"), binary("tax_a.xls")], people)
        self.assertFalse(result.clear)
        self.assertEqual([f.rows[0].issue for f in result.files], ["multiple_tax_slips"] * 3)
        self.assertTrue(all(f.rows[0].tax is None for f in result.files))
        self.assertEqual(result.files[2].rows[0].reported_tax, D("-12.35"))
        self.assertIsNone(result.files[2].rows[1].issue)
        self.assertEqual(result.totals.tax, 0)


class FundPrecheckTests(TestCase):
    def test_chongqing_preserves_sealed_row_not_amount_and_skips_verification_footer(self):
        source = binary("chongqing.xls")
        people = [
            candidate(),
            candidate(
                person_id=2, employee_no="MCE-T002", name="合成员乙", document_number="00000123"
            ),
        ]
        result = check([source], people)
        self.assertTrue(result.clear)
        (file,) = result.files
        self.assertEqual(file.template, Template.FUND_CHONGQING)
        self.assertEqual(
            [(r.number, r.sealed, r.person_id) for r in file.rows], [(4, False, 1), (5, True, 2)]
        )
        self.assertEqual((file.rows[1].personal_fund, file.rows[1].employer_fund), (0, 0))
        self.assertEqual(result.totals, PreviewTotals(D(0), D("9.80"), D("10.10")))

    def test_chongqing_rejects_cent_mismatch_numeric_document_and_unknown_status(self):
        result = check([binary("chongqing_review.xls")], [candidate()])
        rows = result.files[0].rows
        self.assertEqual(
            [(r.number, r.issue) for r in rows[2:]],
            [(6, "fund_amount_mismatch"), (7, "invalid_document"), (8, "fund_status_unconfirmed")],
        )
        self.assertEqual(result.totals.personal_fund, D("9.80"))

    def test_chengdu_reads_o_p_q_and_due_month_not_last_paid_month(self):
        for when in [202612, "2026-12", "2026/12", datetime(2026, 12, 2)]:
            with self.subTest(month=when):
                file = check([chengdu(month=when)], [candidate(fund_entity_id=30)]).files[0]
                self.assertEqual(file.template, Template.FUND_CHENGDU)
                self.assertEqual(
                    [(r.number, r.person_id, r.issue) for r in file.rows], [(3, 1, None)]
                )
                self.assertEqual(file.totals, PreviewTotals(D(0), D("5.01"), D("45.02")))

    def test_chengdu_blocks_date_status_doc_name_and_amount_issues(self):
        cases = [
            (dict(month="2026-11"), "fund_month_mismatch"),
            (dict(month=None), "fund_month_mismatch"),
            (dict(month="202613"), "fund_month_mismatch"),
            (dict(status="未核定"), "fund_status_unconfirmed"),
            (dict(doc=123456789012345678), "invalid_document"),
            (dict(name="不符"), "name_mismatch"),
            (dict(amounts=("45.02", "5.01", "50.04")), "fund_amount_mismatch"),
            (dict(amounts=(-2, 1, -1)), "fund_amount_mismatch"),
        ]
        for opts, code in cases:
            with self.subTest(code=code):
                file = check([chengdu(**opts)], [candidate(fund_entity_id=30)]).files[0]
                self.assertEqual(file.rows[0].issue, code)
                self.assertEqual(file.totals.personal_fund, 0)

    def test_fund_does_not_assume_active_status_or_guess_unknown_headers(self):
        people = [candidate(fund_entity_id=30)]
        result = check(
            [chengdu()], people, rules=replace(RULES, chengdu_active_statuses=frozenset())
        )
        self.assertEqual(result.files[0].rows[0].issue, "fund_status_unconfirmed")
        for col in (1, 7, 10, 14, 15, 16, 17, 18):
            with self.subTest(col=col):
                result = check(
                    [chengdu(mutate=lambda s, n=col: setattr(s.cell(2, n), "value", "意外列名"))],
                    people,
                )
                self.assertEqual(result.files[0].issue, "header_mismatch")

    def test_decimal_money_is_independent_of_outer_formula_precision(self):
        with localcontext(prec=3):
            result = check(
                [chengdu(amounts=("123456.78", "123.45", "123580.23"))],
                [candidate(fund_entity_id=30)],
            )
            self.assertTrue(result.clear)
            self.assertEqual(result.totals.personal_fund, D("123.45"))
            self.assertEqual(result.totals.employer_fund, D("123456.78"))

    def test_invalid_sealed_row_retains_status_not_a_deduction(self):
        result = check(
            [chengdu(status="封存", amounts=(1, None, 3))], [candidate(fund_entity_id=30)]
        )
        row = result.files[0].rows[0]
        self.assertTrue(row.sealed)
        self.assertEqual(row.issue, "invalid_amount")
        self.assertIsNone(row.personal_fund)
        self.assertEqual(result.totals.personal_fund, 0)

    def test_fund_duplicates_with_different_amount_do_not_double_count(self):
        result = check([chengdu(), chengdu(amounts=(1, 2, 3))], [candidate(fund_entity_id=30)])
        self.assertEqual([f.rows[0].issue for f in result.files], ["duplicate_fund_record"] * 2)
        self.assertEqual(result.totals, PreviewTotals(D(0), D(0), D(0)))


class FileBoundaryTests(TestCase):
    def test_conflicting_entity_map_cannot_turn_another_subject_into_weiming(self):
        for invalid in [10, 30, True, 0]:
            with (
                self.subTest(entity=invalid),
                self.assertRaisesRegex(ImportProblem, "^invalid_entity_configuration$"),
            ):
                replace(RULES, weiming_entity_id=invalid)

    def test_tax_leaf_header_may_not_be_replaced_by_group_header(self):
        def move_label(sheet):
            sheet.unmerge_cells("A3:AI3")
            sheet["AG3"] = "应补（退）税额"
            sheet["AG4"] = "其他明细"

        self.assertEqual(
            check([tax_file("B1", mutate=move_label)]).files[0].issue, "header_mismatch"
        )

    def test_no_default_company_or_document_primary_key_fallback(self):
        self.assertEqual(
            check([tax_file("B1")], [candidate()], rules=StatutoryRules()).files[0].issue,
            "entity_mismatch",
        )
        self.assertEqual(
            check([chengdu()], [candidate()]).files[0].rows[0].issue, "person_not_found"
        )
        self.assertEqual(
            check([tax_file("B1")], [candidate(tax_type="非连续劳务")]).files[0].rows[0].issue,
            "tax_type_mismatch",
        )
        result = check(
            [tax_file("B1")], [candidate(), candidate(person_id=2, employee_no="MCE-T002")]
        )
        self.assertEqual(result.files[0].rows[0].issue, "ambiguous_person")

    def test_duplicate_files_even_with_different_names_and_subjects_are_blocked(self):
        one = tax_file("B1")
        result = check([one, replace(one, filename="不同名字.xlsx", entity_id=10)], [candidate()])
        self.assertFalse(result.clear)
        self.assertEqual(result.files[0].fingerprint, result.files[1].fingerprint)
        self.assertEqual(len(result.files[0].fingerprint), 64)
        self.assertEqual([f.issue for f in result.files], ["duplicate_file", "duplicate_file"])
        self.assertFalse(result.files[0].rows)

    def test_extension_magic_corruption_and_privacy(self):
        xls, xlsx = binary("chongqing.xls"), tax_file("B1")
        for filename, data, code in [
            (DOC + ".xls", xlsx.content, "file_format_mismatch"),
            (DOC + ".xlsx", xls.content, "file_format_mismatch"),
            (DOC + ".csv", b"test", "unsupported_extension"),
            (DOC + ".xls", b"<table>sample</table>", "file_format_mismatch"),
            (DOC + ".xls", xls.content[:10], "invalid_workbook"),
            (DOC + ".xlsx", b"PK\x03\x04bad", "invalid_workbook"),
            (DOC + ".xlsx", b"", "file_size_invalid"),
        ]:
            with self.subTest(code=code):
                result = check([StatutoryFile(filename=filename, content=data, entity_id=10)])
                self.assertEqual(result.files[0].issue, code)
                self.assertNotIn(DOC, repr(result))
                self.assertNotIn(DOC, str(asdict(result)))

    def test_row_cell_file_and_archive_limits(self):
        cases = [
            (replace(tax_file("B1"), content=b"0" * (MAX_FILE_BYTES + 1)), "file_size_invalid"),
            (
                tax_file("B2", mutate=lambda s: s.cell(MAX_ROWS + 1, 1, "末行")),
                "sheet_dimensions_exceeded",
            ),
            (tax_file("B2", mutate=lambda s: s.cell(5, 1, "x" * 4097)), "cell_size_exceeded"),
        ]
        stream = BytesIO()
        with ZipFile(stream, "w", ZIP_DEFLATED) as z:
            for i in range(257):
                z.writestr(str(i), b"")
        cases.append(
            (
                StatutoryFile(filename="test.xlsx", content=stream.getvalue(), entity_id=20),
                "archive_limit_exceeded",
            )
        )
        for file, code in cases:
            with self.subTest(code=code):
                self.assertEqual(check([file]).files[0].issue, code)

    def test_unknown_ambiguous_empty_or_damaged_target_sheets_are_not_partially_read(self):
        for damage in (False, True):
            book = Workbook()
            tax_sheet(book.active, "B2", rows=[(NAME, 123, 5)])
            other = tax_sheet(book.create_sheet(), "B3", rows=[(NAME, 123, 6)])
            if damage:
                other["O3"] = "未知"
            file = check([pack(book, 20)]).files[0]
            self.assertEqual(file.issue, "header_mismatch" if damage else "ambiguous_template")
            self.assertFalse(file.rows)
        self.assertEqual(check([tax_file("B2", rows=[])]).files[0].issue, "empty_details")

    def test_invalid_batch_rejected_without_file_data_in_error(self):
        for month, files, code in [
            (date(2026, 12, 4), [tax_file("B2")], "invalid_month"),
            (MONTH, [], "batch_limit_exceeded"),
            (MONTH, [tax_file("B2")] * 17, "batch_limit_exceeded"),
        ]:
            with self.subTest(code=code), self.assertRaisesRegex(ImportProblem, f"^{code}$"):
                precheck_statutory_import(month=month, files=files, candidates=[], rules=RULES)
