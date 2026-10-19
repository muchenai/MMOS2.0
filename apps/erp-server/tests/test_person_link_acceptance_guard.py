"""The acceptance entry point rejects business endpoints before starting Django."""

import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "person_link_acceptance", Path(__file__).parents[1] / "scripts/run_person_link_acceptance.py"
)


def guard():
    module = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(module)
    return module.validate_environment


def environment():
    return {
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": "55445",
        "POSTGRES_DB": "mmos_person_link_acceptance_012345abcdef",
        "DJANGO_SETTINGS_MODULE": "erp_server.settings.test",
        "CELERY_BROKER_URL": "redis://127.0.0.1:55447/0",
        "CELERY_RESULT_BACKEND": "redis://127.0.0.1:55447/1",
    }


def test_accepts_only_dedicated_loopback_database_and_redis():
    guard()(environment())


@pytest.mark.parametrize(
    "key,value",
    [
        ("POSTGRES_HOST", "localhost"),
        ("POSTGRES_HOST", "192.168.1.2"),
        ("POSTGRES_PORT", "5432"),
        ("POSTGRES_DB", "enterprise_erp"),
        ("POSTGRES_DB", "mmos_person_link_acceptance_"),
        ("DJANGO_SETTINGS_MODULE", "erp_server.settings.production"),
        ("CELERY_BROKER_URL", "redis://127.0.0.1:6380/0"),
        ("CELERY_RESULT_BACKEND", "redis://127.0.0.1:55446/1"),
    ],
)
def test_rejects_unsafe_environment_before_any_database_access(key, value):
    with pytest.raises(ValueError, match="isolated acceptance"):
        guard()({**environment(), key: value})


@pytest.mark.parametrize("version", ["8.0.0", "8.2.1"])
def test_accepts_redis_8_runtime(version):
    module = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(module)
    module.validate_redis_info({"redis_version": version})


@pytest.mark.parametrize(
    "info", [{"redis_version": "7.4.6"}, {"redis_version": "9.0.0"}, {}, {"redis_version": None}]
)
def test_rejects_wrong_or_unknown_redis_runtime_before_pytest(info):
    module = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(module)
    with pytest.raises(ValueError, match="Redis 8"):
        module.validate_redis_info(info)
