"""Cash acceptance is explicit and cannot join unrelated default browser fixtures."""

import json
import unittest


class FinanceCashE2EConfigTests(unittest.TestCase):
    def collect(self, selector):
        from test_operating_e2e_config import OperatingE2EConfigTests

        return OperatingE2EConfigTests().collect(selector)

    def test_exact_cash_selector_collects_the_real_cash_flows(self):
        result = self.collect("finance-cash.spec.ts")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        files = [suite["file"] for suite in json.loads(result.stdout)["suites"]]
        self.assertEqual(files, ["finance-cash.spec.ts"])

    def test_an_existing_selector_does_not_load_the_cash_fixtures(self):
        result = self.collect("position-costs.spec.ts")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        files = [suite["file"] for suite in json.loads(result.stdout)["suites"]]
        self.assertNotIn("finance-cash.spec.ts", files)
