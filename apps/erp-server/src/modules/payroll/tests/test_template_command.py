import json
from hashlib import sha256
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

SAMPLES = Path(__file__).parent / "fixtures" / "statutory_import"


def test_format_probe_returns_only_nonpersonal_evidence():
    out = StringIO()
    call_command(
        "check_payroll_templates",
        str(SAMPLES / "chongqing.xls"),
        str(SAMPLES / "tax_a.xls"),
        stdout=out,
    )
    result = json.loads(out.getvalue())
    assert result["mode"] == "FORMAT_ONLY"
    cq, tax = result["files"]
    assert (cq["template"], tax["template"]) == ("FUND_CHONGQING", "TAX_A")
    assert cq["sha256"] == sha256((SAMPLES / "chongqing.xls").read_bytes()).hexdigest()
    assert cq["detail_rows"] > 0 and tax["detail_rows"] > 0
    assert set(cq) == set(tax) == {"index", "template", "sha256", "detail_rows"}


def test_format_probe_does_not_print_filenames_or_partial_results(tmp_path):
    bad = tmp_path / "private-name.xls"
    bad.write_bytes(b"fake")
    out = StringIO()
    with pytest.raises(CommandError, match="file_format_mismatch") as exc:
        call_command("check_payroll_templates", str(SAMPLES / "tax_a.xls"), str(bad), stdout=out)
    assert "private-name" not in str(exc.value) and not out.getvalue()
