import runpy


def test_local_database_defaults_to_ipv4_loopback(monkeypatch):
    """Docker's local PostgreSQL port listens on IPv4, not ::1."""
    monkeypatch.delenv("POSTGRES_HOST", raising=False)

    # base.py uses package-relative imports; run_module executes a fresh copy of the
    # module inside its package, so it reads the environment patched above.
    settings = runpy.run_module("erp_server.settings.base")

    assert settings["DATABASES"]["default"]["HOST"] == "127.0.0.1"
