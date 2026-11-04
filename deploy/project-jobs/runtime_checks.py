"""Explicit deployment checks; snapshot never starts tasks or overwrites state."""

import argparse
import hashlib
import json
import os
import pickle
import sqlite3
from contextlib import closing
from pathlib import Path


def snapshot_schedule(source, target):
    source, target = Path(source).resolve(), Path(target).resolve()
    if target.exists():
        raise FileExistsError(target)
    if not source.is_file():
        raise FileNotFoundError(source)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
        columns = [row[1] for row in original.execute("PRAGMA table_info(Dict)")]
        if columns != ["key", "value"]:
            raise ValueError("Not a SQLite Celery schedule")
        # Exclusive creation prevents accidentally replacing another snapshot.
        with target.open("xb"):
            pass
        with closing(sqlite3.connect(target)) as copied:
            original.backup(copied)
            if copied.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("Schedule snapshot integrity check failed")


def inspect_schedule(path):
    # Only operator-confirmed, trusted local state: shelve contains Python pickles.
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        state = {
            key.decode(): pickle.loads(value)
            for key, value in db.execute("SELECT key,value FROM Dict")
        }
    return {
        "timezone": state.get("tz"),
        "utc_enabled": state.get("utc_enabled"),
        "entries": {
            key: {
                "task": item.task,
                "last_run_at": item.last_run_at.isoformat(),
                "total_run_count": item.total_run_count,
                "schedule": str(item.schedule),
            }
            for key, item in state["entries"].items()
        },
    }


def check_identity_configuration():
    # Read effective Django settings, not os.environ: custom settings may override env_file.
    # Loading settings alone does not initialize apps, query the DB, or publish tasks.
    from django.conf import settings

    tenants = getattr(settings, "FEISHU_ALLOWED_TENANT_KEYS", None)
    if (
        not isinstance(tenants, (list, tuple, set, frozenset))
        or not tenants
        or any(not isinstance(key, str) or not key.strip() or key != key.strip() for key in tenants)
    ):
        raise RuntimeError(
            "FEISHU_ALLOWED_TENANT_KEYS must be a non-empty collection of tenant keys "
            "in effective Django settings; copy the approved web allowlist to the private app env "
            "and verify the settings module loads it."
        )
    canonical = sorted(set(tenants))
    client_id = getattr(settings, "FEISHU_CLIENT_ID", None)
    if not isinstance(client_id, str) or not client_id.strip() or client_id != client_id.strip():
        raise RuntimeError(
            "FEISHU_CLIENT_ID must be the approved web login app ID in effective Django settings; "
            "project and finance app IDs cannot replace the login identity namespace."
        )
    return {
        "allowed_tenant_count": len(canonical),
        "allowed_tenant_fingerprint": hashlib.sha256(
            json.dumps(canonical, separators=(",", ":")).encode()
        ).hexdigest(),
        "iam_configuration_fingerprint": hashlib.sha256(
            json.dumps(
                {"allowed_tenant_keys": canonical, "client_id": client_id},
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest(),
    }


def check_runtime():
    import django
    from django.conf import settings
    from django.db import connection
    from redis import Redis

    django.setup()
    tenant_configuration = check_identity_configuration()
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        if cursor.fetchone() != (1,):
            raise RuntimeError("Database probe failed")
    for url in (settings.CELERY_BROKER_URL, settings.CELERY_RESULT_BACKEND):
        with Redis.from_url(url) as redis:
            if not redis.ping():
                raise RuntimeError("Redis probe failed")
    if not os.access(settings.MEDIA_ROOT, os.R_OK | os.W_OK):
        raise RuntimeError("Media directory must be shared and accessible")
    configuration = {
        name: getattr(settings, name)
        for name in dir(settings)
        if name.startswith(("FEISHU_", "TOS_", "TRIAL_"))
    }
    configuration["SECRET_KEY"] = settings.SECRET_KEY
    configuration["DATABASE_IDENTITY"] = {
        key: settings.DATABASES["default"][key] for key in ("NAME", "USER", "PASSWORD")
    }
    return {
        **tenant_configuration,
        "db": "ok",
        "redis": "ok",
        "media": "accessible",
        "configuration_fingerprint": hashlib.sha256(
            json.dumps(configuration, sort_keys=True, default=str).encode()
        ).hexdigest(),
        "timezone": settings.TIME_ZONE,
        "celery_timezone": settings.CELERY_TIMEZONE,
        "queue": settings.CELERY_TASK_DEFAULT_QUEUE,
        "routes": settings.CELERY_TASK_ROUTES,
        "schedule": {
            name: {**entry, "schedule": str(entry["schedule"])}
            for name, entry in settings.CELERY_BEAT_SCHEDULE.items()
        },
    }


def probe_queues(queues):
    from erp_server.celery import app

    for queue in queues:
        result = app.send_task(
            "celery.accumulate", args=["deployment-probe"], queue=queue, expires=60
        )
        try:
            if result.get(timeout=30) != ["deployment-probe"]:
                raise RuntimeError("Queue probe returned unexpected result")
            print(f"{queue}: roundtrip ok")
        finally:
            result.forget()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    commands.add_parser("check-identity")
    start = commands.add_parser("start")
    start.add_argument("process", nargs=argparse.REMAINDER)
    snapshot = commands.add_parser("snapshot")
    snapshot.add_argument("source")
    snapshot.add_argument("target")
    inspect = commands.add_parser("inspect")
    inspect.add_argument("path")
    inspect.add_argument("--trusted-local-state", action="store_true", required=True)
    probe = commands.add_parser("probe")
    probe.add_argument("--queue", action="append", required=True)
    args = parser.parse_args()
    if args.command == "snapshot":
        snapshot_schedule(args.source, args.target)
        print("Schedule snapshot created; no tasks started")
    elif args.command == "inspect":
        print(json.dumps(inspect_schedule(args.path), sort_keys=True))
    elif args.command == "check":
        print(json.dumps(check_runtime(), sort_keys=True, default=str))
    elif args.command == "check-identity":
        print(json.dumps(check_identity_configuration(), sort_keys=True))
    elif args.command == "start":
        if not args.process:
            parser.error("start requires a process command")
        print(json.dumps(check_identity_configuration(), sort_keys=True), flush=True)
        # Replace the guard so the existing Docker init forwards signals to Celery.
        os.execvp(args.process[0], args.process)
    else:
        probe_queues(args.queue)


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as error:
        raise SystemExit(str(error)) from None
