"""Backend gate safety primitives; no service access at import time."""

import os
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from urllib.parse import urlsplit

from .planner import read_history

REDIS_KEYS = ("REDIS_URL", "CELERY_BROKER_URL", "CELERY_RESULT_BACKEND")


class ConfigurationError(ValueError):
    """Safe configuration diagnostic containing field names, never credentials."""


def check_sdk_import():
    """Fail before expensive tests when a deep Windows venv cannot load SDK modules."""
    import importlib

    try:
        importlib.import_module("lark_oapi")
    except ImportError:
        raise ConfigurationError(
            "Feishu SDK import failed; use a short UV_PROJECT_ENVIRONMENT path "
            "and run uv sync --locked before retrying"
        ) from None


def test_database_name(database):
    return f"test_mmos_granular_{sha256(database.encode()).hexdigest()[:20]}"


def shard_environment(inherited, run_id, index, pg_port, redis_port, password, repo):
    if not re.fullmatch(r"[0-9a-f]{12}", run_id) or type(index) is not int or not 0 <= index < 4:
        raise ValueError("Invalid run identity or shard index (0..3)")
    env = {
        k: v
        for k, v in inherited.items()
        if not k.startswith(
            (
                "FEISHU_",
                "TOS_",
                "POSTGRES_",
                "REDIS_",
                "CELERY_",
                "DJANGO_",
                "PYTEST_",
                "PYTHON",
                "MMOS_",
                "DATABASE_",
            )
        )
    }
    env.update(
        {
            "DJANGO_SETTINGS_MODULE": "erp_server.settings.test",
            "TOS_ENABLED": "false",
            "POSTGRES_DB": f"mmos_gate_{run_id}_{index}",
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_PORT": str(pg_port),
            "POSTGRES_USER": "mmos_gate",
            "POSTGRES_PASSWORD": password,
            "POSTGRES_CONNECT_TIMEOUT": "3",
            "PYTHONIOENCODING": "utf-8",
            "PYTEST_ADDOPTS": "",
            "PYTHONPATH": os.pathsep.join(
                (str(repo / "scripts"), str(repo / "apps/erp-server/src"))
            ),
        }
    )
    for offset, key in enumerate(REDIS_KEYS):
        env[key] = f"redis://127.0.0.1:{redis_port}/{index * 3 + offset}"
    return env


def validate_config(env, snapshot):
    required = (*REDIS_KEYS, "POSTGRES_DB", "POSTGRES_HOST", "POSTGRES_PORT")
    for key in required:
        if not env.get(key):
            raise ConfigurationError(f"Explicit test configuration required: {key}")
    expected = {
        "settings": "erp_server.settings.test",
        "database": env["POSTGRES_DB"],
        "host": env["POSTGRES_HOST"],
        "port": str(env["POSTGRES_PORT"]),
        "test_database": test_database_name(env["POSTGRES_DB"]),
        "cache": env["REDIS_URL"],
        "broker": env["CELERY_BROKER_URL"],
        "result": env["CELERY_RESULT_BACKEND"],
    }
    if snapshot != expected:
        # Never print connection strings: they may carry credentials.
        mismatched = ", ".join(key for key in expected if snapshot.get(key) != expected[key])
        raise ConfigurationError(f"Resolved test configuration mismatch: {mismatched}")
    stores = set()
    for key in REDIS_KEYS:
        url = urlsplit(env[key])
        if (
            url.scheme != "redis"
            or url.hostname not in {"127.0.0.1", "localhost", "::1"}
            or url.query
            or url.fragment
            or not re.fullmatch(r"/\d+", url.path)
        ):
            raise ConfigurationError(
                "Test Redis must use an explicit local database without query overrides"
            )
        stores.add((url.port or 6379, int(url.path[1:])))
    if len(stores) != 3:
        raise ConfigurationError(
            "Cache, broker and result storage must use separate Redis databases"
        )


def parallel_groups(groups, worker, jobs):
    if type(jobs) is not int or not 1 <= jobs <= 4:
        raise ValueError("jobs must be 1..4")
    with ThreadPoolExecutor(max_workers=jobs) as executor:
        return list(executor.map(worker, groups))


def validate_results(nodes, reports, codes):
    if not codes or len(codes) != len(reports) or any(code != 0 for code in codes):
        raise ValueError("One or more shards failed or produced no result")
    history = read_history(reports, nodes)
    if set(history["durations"]) != set(nodes) or history["unknown_history"]:
        raise ValueError("Executed test coverage differs from the collected selection")
    for report in reports:
        root = ET.parse(report).getroot()
        if list(root.iter("failure")) or list(root.iter("error")):
            raise ValueError("JUnit contains failed tests despite successful process exit")


def _validated_test_db():
    """Validate explicit Django test settings and return (settings, db_dict)."""
    import django
    from django.conf import settings
    from erp_server.celery import app

    django.setup()
    db = settings.DATABASES["default"]
    validate_config(
        os.environ,
        {
            "settings": settings.SETTINGS_MODULE,
            "database": db["NAME"],
            "host": db["HOST"],
            "port": str(db["PORT"]),
            "test_database": db["TEST"]["NAME"],
            "cache": settings.CACHES["default"]["LOCATION"],
            "broker": app.conf.broker_url,
            "result": app.conf.result_backend,
        },
    )
    return settings, db


def worker_test_database_names(base_test_database, workers, *, max_workers=8):
    if not base_test_database.startswith("test_mmos_granular_"):
        raise ConfigurationError("Refusing to clone into an unprotected test database name")
    if type(workers) is not int or not 1 <= workers <= max_workers:
        raise ConfigurationError(f"workers must be between 1 and {max_workers}")
    return [f"{base_test_database}_gw{index}" for index in range(workers)]


def preflight():
    """Read-only checks against resolved settings, before any test database creation."""
    import psycopg
    from redis import Redis

    _, db = _validated_test_db()
    with psycopg.connect(
        dbname=db["NAME"],
        user=db["USER"],
        password=db["PASSWORD"],
        host=db["HOST"],
        port=db["PORT"],
        connect_timeout=3,
    ) as conn:
        if conn.info.server_version // 10000 != 18:
            raise ConfigurationError("Tests require PostgreSQL 18")
        if not conn.execute(
            "SELECT rolcreatedb OR rolsuper FROM pg_roles WHERE rolname = current_user"
        ).fetchone()[0]:
            raise ConfigurationError("Test role cannot create its isolated test database")
    for key in REDIS_KEYS:
        with Redis.from_url(os.environ[key], socket_connect_timeout=2, socket_timeout=2) as client:
            client.ping()
    print(
        "Preflight passed: resolved test settings, PostgreSQL 18, cache, broker, result", flush=True
    )


def clone_test_databases(workers):
    """Clone the migrated base database into each pytest-xdist worker's test database."""
    import psycopg
    from psycopg import sql

    settings, db = _validated_test_db()
    max_workers = getattr(settings, "XDIST_MAX_WORKERS", 8)
    targets = worker_test_database_names(db["TEST"]["NAME"], workers, max_workers=max_workers)
    template_db = db["NAME"]
    started = time.monotonic()
    with psycopg.connect(
        dbname="postgres",
        user=db["USER"],
        password=db["PASSWORD"],
        host=db["HOST"],
        port=db["PORT"],
        connect_timeout=5,
        autocommit=True,
    ) as conn:
        if conn.info.server_version // 10000 != 18:
            raise ConfigurationError("Tests require PostgreSQL 18")
        if not conn.execute(
            "SELECT rolcreatedb OR rolsuper FROM pg_roles WHERE rolname = current_user"
        ).fetchone()[0]:
            raise ConfigurationError("Test role cannot create its isolated test database")
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = %s AND pid <> pg_backend_pid()",
            (template_db,),
        )
        for target in targets:
            conn.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(target))
            )
            conn.execute(
                sql.SQL("CREATE DATABASE {} WITH TEMPLATE {} STRATEGY = FILE_COPY").format(
                    sql.Identifier(target),
                    sql.Identifier(template_db),
                )
            )
    elapsed = time.monotonic() - started
    print(
        f"Cloned {len(targets)} worker test databases from migrated template in {elapsed:.2f}s",
        flush=True,
    )


if __name__ == "__main__":
    try:
        preflight()
    except Exception as exc:
        # Driver exceptions can include credentials; disclose type, not raw connection errors.
        detail = str(exc) if isinstance(exc, ConfigurationError) else type(exc).__name__
        print(f"Preflight failed: {detail}; check explicit test service configuration")
        raise SystemExit(2) from None
