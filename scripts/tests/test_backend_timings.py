"""Use a real pytest subprocess to verify setup/call/teardown timing reports."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class TimingTests(unittest.TestCase):
    def test_real_pytest_writes_each_phase_and_does_not_hide_failures(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "test_sample.py").write_text(
                "def test_pass():\n    assert True\n\ndef test_fail():\n    assert False\n",
                encoding="utf-8",
            )
            report = root / "phases.json"
            env = {
                **os.environ,
                "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
                "PYTEST_ADDOPTS": "",
                "MMOS_TEST_TIMINGS": str(report),
                "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
            }
            result = subprocess.run(
                [sys.executable, "-m", "pytest", "-p", "test_gate.timings", "-q", "test_sample.py"],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertTrue(report.exists(), result.stderr)
            data = json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(data["exit_code"], 1)
            self.assertEqual(len(data["tests"]), 2)
            self.assertEqual(
                set(data["tests"]["test_sample.py::test_pass"]), {"setup", "call", "teardown"}
            )
            self.assertEqual(
                data["tests"]["test_sample.py::test_fail"]["call"]["outcome"], "failed"
            )
