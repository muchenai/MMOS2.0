import subprocess
import sys
from pathlib import Path


def test_openapi_export_uses_lf_for_cross_platform_contract_comparison(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    output = tmp_path / "schema.json"
    subprocess.run(
        [sys.executable, "scripts/export_openapi.py", "--output", str(output)],
        cwd=backend,
        check=True,
        capture_output=True,
    )

    content = output.read_bytes()
    assert b"\n" in content
    assert b"\r" not in content
