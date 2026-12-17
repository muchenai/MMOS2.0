"""不加载 Django 的合成明细契约回归，亦可由标准库 unittest 独立运行。"""

from datetime import date
from unittest import TestCase

from modules.payroll.use_cases.salary_source_details import (
    claim_modes,
    conflicting_claims,
    legacy_may_overlap,
    may_reuse,
    normalize_source_rows,
    one_time_month_status,
    social_fee_month,
)

DEC = date(2026, 12, 1)
JAN = date(2027, 1, 1)
PERIOD = "2026-12"


def payment(ref, amount):
    return {"detail_id": ref, "AW": amount, "AX": "0", "AY": "0", "employer_social": amount}


def insurance(lines, amount):
    return {"payment_details": lines, "AW": amount, "AX": "0", "AY": "0", "employer_social": amount}


def special(index=0, **changes):
    return {
        "instance_code": "SYN-APP",
        "detail_index": index,
        "beneficiary_index": 0,
        "payout_month": PERIOD,
        "kind": "ONE_TIME",
        "amount": "40.00",
        **changes,
    }


class SalarySourceDetailsTests(TestCase):
    def test_one_time_approval_needs_its_exact_payout_month(self):
        for month in (DEC, JAN):
            self.assertEqual(one_time_month_status(None, month)[0], "PENDING_EFFECTIVE")
        self.assertEqual(one_time_month_status(JAN, DEC)[0], "PENDING_EFFECTIVE")
        self.assertEqual(one_time_month_status(DEC, DEC)[0], "ACTIVE")
        self.assertEqual(one_time_month_status(DEC, JAN)[0], "EXPIRED_STOPPED")

    def test_same_fee_month_distinct_equal_payments_reconcile_each_column(self):
        first, second = payment("SYN-RECEIPT-A:2", "20"), payment("SYN-RECEIPT-B:2", "20")
        row = normalize_source_rows("insurance", PERIOD, {9: insurance([second, first], "40")})[9]
        self.assertEqual(
            [line["detail_id"] for line in row["payment_details"]],
            [first["detail_id"], second["detail_id"]],
        )
        self.assertEqual(row["payment_details"][0]["employer_social"], "20.00")
        self.assertEqual(social_fee_month(DEC, "2027-01", "M+1"), JAN)
        self.assertEqual(social_fee_month(JAN, "2027-01", "M"), JAN)

    def test_nonzero_totals_need_complete_reconciling_original_lines(self):
        line = payment("SYN-A", "20")
        for candidate in (
            {"AW": "1"},
            {"employer_social": "3"},
            insurance([line], "40"),
            insurance([line, line], "40"),
            insurance([payment("", "20")], "20"),
            insurance([{**line, "AX": "1"}], "20"),
            insurance([{**line, "AW": "0.001"}], "20"),
            insurance([{**line, "employer_social": None}], "20"),
        ):
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                normalize_source_rows("insurance", PERIOD, {1: candidate})
        row = insurance([line], "20")
        with self.assertRaises(ValueError):
            normalize_source_rows("insurance", PERIOD, {1: row, 2: row})
        self.assertEqual(
            normalize_source_rows("insurance", PERIOD, {1: {"AW": "0"}})[1]["payment_details"], []
        )
        for fee in ("2026-11", "2027-02", "2027-01-01", None):
            with self.assertRaises(ValueError):
                social_fee_month(DEC, fee, "M+1")

    def test_benefits_use_approval_detail_and_beneficiary_not_total_or_release(self):
        lines = [special(1), special(beneficiary_index=1), special(kind="RECURRING")]
        rows = normalize_source_rows(
            "benefits", PERIOD, {1: {"AK": "120", "special_details": lines}}
        )
        self.assertEqual(
            claim_modes("benefits", rows[1]["special_details"]),
            {
                "SYN-APP:0:0": True,
                "SYN-APP:0:1": False,
                "SYN-APP:1:0": False,
            },
        )
        for detail in (
            special(payout_month=None),
            special(payout_month="2027-01"),
            special(instance_code=""),
            special(detail_index=False),
            special(kind="OTHER"),
        ):
            with self.assertRaises(ValueError):
                normalize_source_rows(
                    "benefits", PERIOD, {1: {"AK": "40", "special_details": [detail]}}
                )
        with self.assertRaises(ValueError):
            normalize_source_rows("benefits", PERIOD, {1: {"AK": "40"}})
        with self.assertRaises(ValueError):
            normalize_source_rows(
                "benefits", PERIOD, {1: {"AK": "0", "special_details": [special()]}}
            )

    def test_only_original_holder_and_mode_can_inherit(self):
        owner = (1, DEC, JAN, False)
        self.assertTrue(may_reuse(owner, 1, DEC, JAN, False))
        self.assertFalse(may_reuse(owner, 1, JAN, JAN, False))
        self.assertFalse(may_reuse(owner, 1, DEC, DEC, False))
        self.assertFalse(may_reuse(owner, 2, DEC, JAN, False))
        self.assertFalse(may_reuse(owner, 1, JAN, JAN, True))
        self.assertTrue(may_reuse((1, DEC, DEC, True), 1, JAN, JAN, True))

    def test_competing_publications_before_and_after_first_close(self):
        candidates = {"receipt:1": (7, False), "backpay:2": (9, False)}
        other = {"receipt:1"}
        for month in (DEC, JAN):
            self.assertEqual(set(conflicting_claims(candidates, {}, month, JAN, other)), {7})
        owner = {"receipt:1": (7, DEC, JAN, False)}
        self.assertEqual(conflicting_claims(candidates, owner, DEC, JAN, other), {})
        self.assertEqual(set(conflicting_claims(candidates, owner, JAN, JAN, other)), {7})

    def test_legacy_charge_can_include_employer_only_or_company_borne(self):
        zero = {
            "columns": {"AW": "0", "AX": "0", "AY": "0", "AK": "0"},
            "company_borne_social": "0",
            "cost_allocations": [{"employer_social": "0"}],
        }
        self.assertFalse(legacy_may_overlap("insurance", zero, DEC, JAN))
        self.assertFalse(legacy_may_overlap("benefits", zero, DEC, JAN))
        self.assertTrue(legacy_may_overlap("benefits", [], DEC, JAN))
        self.assertTrue(legacy_may_overlap("insurance", {"source_refs": ["旧版本"]}, DEC, JAN))
        for change in (
            {"cost_allocations": [{"employer_social": "1"}]},
            {"company_borne_social": "1"},
            {"columns": {}},
            {"columns": ["AW"]},
            {"cost_allocations": []},
        ):
            with self.subTest(change=change):
                self.assertTrue(legacy_may_overlap("insurance", {**zero, **change}, DEC, JAN))
        prior = {"columns": {"AK": "40"}, "fee_months": {"social": "2026-12"}}
        self.assertTrue(legacy_may_overlap("benefits", prior, DEC, JAN))
        self.assertFalse(legacy_may_overlap("insurance", prior, DEC, JAN))
        self.assertTrue(
            legacy_may_overlap(
                "insurance", {**prior, "source_refs": {"social_fee_month": "2027-01"}}, DEC, JAN
            )
        )
