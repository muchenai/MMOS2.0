import json
import subprocess
import sys
from importlib.metadata import version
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
    schema = json.loads(output.read_text(encoding="utf-8"))
    assert schema["info"]["title"] == "MMOS API"


def test_installed_distribution_is_mmos_server():
    assert version("mmos-server") == "0.1.0"
