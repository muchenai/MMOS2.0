"""Guarded, synthetic person-link acceptance; never accepts a business database."""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path


def validate_environment(environment):
    required = {
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": "55445",
        "DJANGO_SETTINGS_MODULE": "erp_server.settings.test",
        "CELERY_BROKER_URL": "redis://127.0.0.1:55447/0",
        "CELERY_RESULT_BACKEND": "redis://127.0.0.1:55447/1",
    }
    if any(environment.get(key) != value for key, value in required.items()) or not re.fullmatch(
        r"mmos_person_link_acceptance_[0-9a-f]{12}", environment.get("POSTGRES_DB", "")
    ):
        raise ValueError("Refusing non-isolated acceptance environment")


def validate_redis_info(info):
    version = info.get("redis_version")
    if not isinstance(version, str) or not re.fullmatch(r"8\.\d+\.\d+(?:[-+].*)?", version):
        raise ValueError("Isolated acceptance requires Redis 8")


def main():
    validate_environment(os.environ)
    server_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--related", action="store_true", help="Run all related regression families"
    )
    args = parser.parse_args()
    # Only the fixed pytest command is accepted, never arbitrary management commands.
    # Redis is real and dedicated; workers are driven synchronously by the tests.
    import redis

    with redis.Redis.from_url(os.environ["CELERY_BROKER_URL"]) as client:
        if not client.ping():
            raise RuntimeError("Isolated Redis unavailable")
        validate_redis_info(client.info("server"))
    tests = [
        "tests/test_person_link_acceptance_guard.py",
        "tests/test_person_link_acceptance.py",
        "tests/test_directory_execution.py",
    ]
    if args.related:
        tests = sorted(
            {
                str(path.relative_to(server_root))
                for pattern in (
                    "test_person_link*.py",
                    "test_directory*.py",
                    "test_approval*.py",
                    "test_hr_display*.py",
                    "test_hr_approval*.py",
                    "test_sync_permission*.py",
                )
                for path in (server_root / "tests").glob(pattern)
            }
        )
    return subprocess.call(
        [sys.executable, "-m", "pytest", *tests, "-q", "--tb=short", "-o", "addopts="],
        cwd=server_root,
    )


if __name__ == "__main__":
    raise SystemExit(main())
