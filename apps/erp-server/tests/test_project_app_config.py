import json

import pytest
from django.core.exceptions import ImproperlyConfigured

from erp_server.settings import project_app


def test_file_is_authoritative_and_rejects_unknown_or_blank_fields(tmp_path):
    path = tmp_path / "project.json"
    valid = {"FEISHU_PROJECT_APP_ID": "app", "FEISHU_PROJECT_APP_SECRET": "secret", "version": "v2"}
    path.write_text(json.dumps(valid))
    assert project_app.load_project_app_config(str(path)) == valid
    for invalid in (
        {**valid, "UNKNOWN": "x"},
        {**valid, "version": ""},
        {**valid, "FEISHU_PROJECT_APP_SECRET": "  "},
        [],
        {"version": "v2"},
    ):
        path.write_text(json.dumps(invalid))
        with pytest.raises(ImproperlyConfigured, match="project_app_config_invalid"):
            project_app.load_project_app_config(str(path))


def test_missing_malformed_duplicate_config_never_falls_back(tmp_path):
    path = tmp_path / "project.json"
    for contents in (None, "{bad", '{"version":"v1","version":"v2"}'):
        if contents is not None:
            path.write_text(contents)
        with pytest.raises(ImproperlyConfigured, match="project_app_config_invalid"):
            project_app.load_project_app_config(str(path))


def test_monitoring_flag_is_loaded_from_environment():
    import os
    import subprocess
    import sys

    environment = {**os.environ, "OUTPUT_RUNTIME_MONITORING_ENABLED": "true"}
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from erp_server.settings import base; "
            "assert base.OUTPUT_RUNTIME_MONITORING_ENABLED is True",
        ],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_reminder_observer_can_start_without_loading_broken_business_credentials(tmp_path):
    import os
    import subprocess
    import sys

    path = tmp_path / "missing-project-settings.json"
    environment = {
        **os.environ,
        "FEISHU_PROJECT_APP_CONFIG_FILE": "",
        "FEISHU_PROJECT_APP_ID": "",
        "FEISHU_PROJECT_APP_SECRET": "",
        "REMINDER_PROJECT_APP_CONFIG_FILE": str(path),
    }
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import os; from erp_server.settings import base; "
            "assert base.REMINDER_PROJECT_APP_CONFIG_FILE == "
            "os.environ['REMINDER_PROJECT_APP_CONFIG_FILE']; "
            "assert not base.FEISHU_PROJECT_APP_ID; "
            "assert not base.FEISHU_PROJECT_APP_SECRET",
        ],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_worker_ready_signal_uses_run_nonce_and_effective_config(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from django.core.cache import cache
    from django.test import override_settings

    from erp_server.celery import announce_project_worker_ready

    (tmp_path / "REVISION").write_text("actual-revision")
    monkeypatch.setenv("PROJECT_JOBS_RUN_NONCE", "this-run")
    with override_settings(
        BASE_DIR=tmp_path,
        FEISHU_PROJECT_APP_CONFIG_VERSION="v3",
        CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    ):
        announce_project_worker_ready(sender=SimpleNamespace(hostname="worker@node"))
        result = cache.get("project-jobs:ready:this-run")
        assert {key: result[key] for key in ("nonce", "node", "revision", "config_version")} == {
            "nonce": "this-run",
            "node": "worker@node",
            "revision": "actual-revision",
            "config_version": "v3",
        }
        assert result["storage_backend"] == "LOCAL"
        assert len(result["storage_profile_fingerprint"]) == 64
        cache.delete("project-jobs:ready:this-run")
