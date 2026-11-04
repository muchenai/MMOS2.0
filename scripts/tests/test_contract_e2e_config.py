"""Contract browser acceptance stays opt-in to the owned fixture runner."""

import json
import unittest


class ContractE2EConfigTests(unittest.TestCase):
    def collect(self, selector):
        from test_operating_e2e_config import OperatingE2EConfigTests

        return OperatingE2EConfigTests().collect(selector)

    def test_exact_selector_collects_only_contract_acceptance(self):
        result = self.collect("contracts.spec.ts")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        files = [suite["file"] for suite in json.loads(result.stdout)["suites"]]
        self.assertEqual(files, ["contracts.spec.ts"])

    def test_other_selector_does_not_collect_contract_acceptance(self):
        result = self.collect("position-costs.spec.ts")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        files = [suite["file"] for suite in json.loads(result.stdout)["suites"]]
        self.assertNotIn("contracts.spec.ts", files)
