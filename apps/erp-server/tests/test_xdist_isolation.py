"""pytest-xdist workers must not share Redis databases or media directories."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
PROBE = (
    "from django.conf import settings;"
    "print(settings.CACHES['default']['LOCATION']);"
    "print(settings.MEDIA_ROOT.as_posix())"
)


def _load_test_settings(worker):
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"PYTEST_XDIST_WORKER", "DJANGO_SETTINGS_MODULE"}
    }
    env.update(
        DJANGO_SETTINGS_MODULE="erp_server.settings.test",
        PYTHONPATH=str(SRC),
        REDIS_URL="redis://cache.invalid:6390/0",
    )
    if worker is not None:
        env["PYTEST_XDIST_WORKER"] = worker
    return subprocess.run(
        [sys.executable, "-c", PROBE],
        cwd=SRC,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_serial_run_keeps_the_configured_cache_and_media():
    result = _load_test_settings(None)
    assert result.returncode == 0, result.stderr
    location, media = result.stdout.splitlines()
    assert location == "redis://cache.invalid:6390/0"
    assert "/xdist/" not in media


@pytest.mark.parametrize(("worker", "database"), [("gw0", 8), ("gw3", 11), ("gw7", 15)])
def test_each_worker_gets_its_own_redis_database_and_media_directory(worker, database):
    result = _load_test_settings(worker)
    assert result.returncode == 0, result.stderr
    location, media = result.stdout.splitlines()
    assert location == f"redis://cache.invalid:6390/{database}"
    assert media.endswith(f"/media/xdist/{worker}")


@pytest.mark.parametrize("worker", ["gw8", "gw15", "master"])
def test_workers_without_a_free_redis_database_fail_fast(worker):
    result = _load_test_settings(worker)
    assert result.returncode != 0
    assert "ImproperlyConfigured" in result.stderr
    assert "-n 8" in result.stderr
