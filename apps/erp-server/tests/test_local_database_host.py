import runpy
from pathlib import Path


def test_local_database_defaults_to_ipv4_loopback(monkeypatch):
    """Docker's local PostgreSQL port listens on IPv4, not ::1."""
    monkeypatch.delenv("POSTGRES_HOST", raising=False)
    settings_file = Path(__file__).resolve().parents[1] / "src/erp_server/settings/base.py"

    settings = runpy.run_path(str(settings_file))

    assert settings["DATABASES"]["default"]["HOST"] == "127.0.0.1"
