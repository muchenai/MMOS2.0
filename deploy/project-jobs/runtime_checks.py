"""Explicit deployment checks; snapshot never starts tasks or overwrites state."""

import argparse
import hashlib
import json
import os
import pickle
import signal
import sqlite3
import subprocess
import sys
import time
import uuid
from contextlib import closing
from datetime import UTC, datetime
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
        raise RuntimeError("FEISHU_ALLOWED_TENANT_KEYS_invalid")
    canonical = sorted(set(tenants))
    client_id = getattr(settings, "FEISHU_CLIENT_ID", None)
    if not isinstance(client_id, str) or not client_id.strip() or client_id != client_id.strip():
        raise RuntimeError("FEISHU_CLIENT_ID_invalid")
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
    from modules.integration.storage_profiles import check_storage_runtime

    storage_status = check_storage_runtime()
    return {
        **tenant_configuration,
        "db": "ok",
        "redis": "ok",
        **storage_status,
        **runtime_manifest(),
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


OUTPUT_TASK = "modules.annotation.tasks.execute_output_sync_task"


def actual_revision(base_dir):
    revision_file = Path(base_dir) / "REVISION"
    if revision_file.is_file():
        return revision_file.read_text(encoding="utf-8").strip() or "unknown"
    try:
        revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=base_dir,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip()
        dirty = subprocess.check_output(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=base_dir,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip()
        return revision + ("-dirty" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def runtime_manifest():
    from django.conf import settings
    from modules.integration.storage_profiles import storage_profile_manifest

    return {
        **storage_profile_manifest(),
        "revision": actual_revision(settings.BASE_DIR),
        "config_version": getattr(settings, "FEISHU_PROJECT_APP_CONFIG_VERSION", ""),
        "credential_presence": bool(
            settings.FEISHU_PROJECT_APP_ID and settings.FEISHU_PROJECT_APP_SECRET
        ),
    }


def check_storage():
    import django

    django.setup()
    from modules.integration.storage_profiles import check_storage_runtime

    return check_storage_runtime()


def validate_essentials(settings, registered, output_queue, queues):
    required = (
        "FEISHU_PROJECT_APP_ID",
        "FEISHU_PROJECT_APP_SECRET",
        "FEISHU_PROJECT_APP_CONFIG_FILE",
        "FEISHU_PROJECT_APP_CONFIG_VERSION",
    )
    if any(not getattr(settings, name, "") for name in required):
        raise RuntimeError("project_app_configuration_missing")
    if OUTPUT_TASK not in registered:
        raise RuntimeError("output_sync_task_not_registered")
    if not queues or output_queue not in queues:
        raise RuntimeError("output_sync_queue_not_consumed")


def preflight(queues):
    # Validate IAM before app initialization or any infrastructure side effect.
    check_identity_configuration()

    import django
    from django.conf import settings
    from django.core.cache import cache
    from django.db import connection
    from erp_server.celery import app
    from modules.integration.storage_profiles import check_storage_runtime
    from redis import Redis

    django.setup()
    app.loader.import_default_modules()
    route = app.amqp.router.route({}, OUTPUT_TASK)
    output_queue = route.get("queue", app.conf.task_default_queue)
    output_queue = getattr(output_queue, "name", output_queue)
    validate_essentials(settings, app.tasks, output_queue, queues)
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        if cursor.fetchone() != (1,):
            raise RuntimeError("database_unavailable")
    for url in (settings.CELERY_BROKER_URL, settings.CELERY_RESULT_BACKEND):
        with Redis.from_url(url, socket_connect_timeout=3, socket_timeout=3) as client:
            if not client.ping():
                raise RuntimeError("redis_unavailable")
    cache.set("project-jobs:preflight", True, timeout=10)
    if cache.get("project-jobs:preflight") is not True:
        raise RuntimeError("cache_unavailable")
    manifest = runtime_manifest()
    if manifest["revision"] == "unknown":
        raise RuntimeError("runtime_revision_missing")
    return {**manifest, **check_storage_runtime()}


def compare_manifests(manifests):
    if not manifests:
        return False
    first = manifests[0]
    return all(
        item.get("credential_presence") is True
        and item.get("revision") not in (None, "", "unknown")
        and not item.get("revision", "").endswith("-dirty")
        and item.get("revision") == first.get("revision")
        and item.get("config_version")
        and item.get("config_version") == first.get("config_version")
        and item.get("storage_backend") in {"LOCAL", "TOS"}
        and bool(item.get("storage_profile_fingerprint"))
        and all(key in item for key in STORAGE_MANIFEST_FIELDS)
        and all(item.get(key) == first.get(key) for key in STORAGE_MANIFEST_FIELDS)
        for item in manifests
    )


STORAGE_MANIFEST_FIELDS = (
    "storage_backend",
    "storage_config_version",
    "storage_profile_fingerprint",
)


def ready_matches(value, nonce, node, manifest):
    return isinstance(value, dict) and all(
        value.get(key) == expected
        for key, expected in {
            "nonce": nonce,
            "node": node,
            "revision": manifest["revision"],
            "config_version": manifest["config_version"],
            **{key: manifest[key] for key in STORAGE_MANIFEST_FIELDS},
        }.items()
    )


def wait_worker_ready(child, cache, nonce, node, manifest, timeout=60):
    deadline = time.monotonic() + timeout
    key = f"project-jobs:ready:{nonce}"
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise RuntimeError("worker_exited_before_ready")
        if ready_matches(cache.get(key), nonce, node, manifest):
            cache.delete(key)
            return
        time.sleep(0.25)
    raise RuntimeError("worker_ready_timeout")


def supervise(role, node, queues, command):
    from django.core.cache import cache

    manifest = preflight(queues)
    if not command:
        raise RuntimeError("child_command_missing")
    nonce = uuid.uuid4().hex
    key = f"project-jobs:heartbeat:{role}"
    cache.delete(key)
    child_env = {**os.environ, "PROJECT_JOBS_RUN_NONCE": nonce}
    child = subprocess.Popen(command, env=child_env)
    previous_handlers = {}
    for signum in (signal.SIGTERM, signal.SIGINT):
        previous_handlers[signum] = signal.signal(
            signum, lambda number, frame: child.send_signal(number)
        )
    try:
        if role == "worker":
            wait_worker_ready(child, cache, nonce, node, manifest)
        while child.poll() is None:
            payload = {
                **manifest,
                "node": node,
                "queues": queues,
                "ready": True,
                "timestamp": datetime.now(UTC).isoformat(),
            }
            try:
                cache.set(key, payload, timeout=120)
            except Exception:
                # Do not mask task completion or leak connection details; TTL becomes offline.
                print("heartbeat_cache_unavailable", file=sys.stderr, flush=True)
            try:
                returncode = child.wait(timeout=30)
                break
            except subprocess.TimeoutExpired:
                continue
        else:
            returncode = child.returncode
        return returncode if returncode >= 0 else 128 - returncode
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=15)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        for signum, handler in previous_handlers.items():
            signal.signal(signum, handler)
        try:
            current = cache.get(key)
            if current and current.get("node") == node:
                cache.delete(key)
        except Exception:
            pass


def token_check():
    import httpx
    from django.conf import settings

    with httpx.Client(timeout=15, follow_redirects=False) as client:
        response = client.post(
            "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
            json={
                "app_id": settings.FEISHU_PROJECT_APP_ID,
                "app_secret": settings.FEISHU_PROJECT_APP_SECRET,
            },
        )
        response.raise_for_status()
        body = response.json()
        if body.get("code") != 0 or not body.get("tenant_access_token"):
            raise RuntimeError("project_app_token_check_failed")
    return "ok"


def audit(compare_paths=(), expected_revision=None, check_token=False, source_url=None):
    import django
    from django.core.cache import cache
    from erp_server.celery import app

    django.setup()
    current = runtime_manifest()
    manifests = [current]
    heartbeats = {role: cache.get(f"project-jobs:heartbeat:{role}") for role in ("worker", "beat")}
    manifests.extend(item for item in heartbeats.values() if item)
    for path in compare_paths:
        manifests.append(json.loads(Path(path).read_text(encoding="utf-8")))
    queues = app.control.inspect(timeout=5).active_queues() or {}
    result = {
        "manifest": current,
        "heartbeats": heartbeats,
        "active_queues": {node: [q["name"] for q in items] for node, items in queues.items()},
        "aligned": bool(all(heartbeats.values()) and compare_manifests(manifests)),
    }
    route = app.amqp.router.route({}, OUTPUT_TASK)
    output_queue = route.get("queue", app.conf.task_default_queue)
    output_queue = getattr(output_queue, "name", output_queue)
    worker = heartbeats.get("worker") or {}
    consumer_queues = result["active_queues"].get(worker.get("node"), [])
    result["output_queue_consumed"] = output_queue in consumer_queues
    result["aligned"] = bool(
        result["aligned"] and result["output_queue_consumed"] and worker.get("ready") is True
    )
    if expected_revision and current["revision"] != expected_revision:
        result["aligned"] = False
    if check_token:
        result["token_check"] = token_check()
    if source_url:
        from modules.integration import services

        locator = services.resolve_project_table_source(source_url)
        snapshot = services.read_project_table_source(locator, schema_only=True)
        result["source_schema"] = {
            "complete": snapshot.complete,
            "column_count": len(snapshot.headers),
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    commands.add_parser("check-identity")
    commands.add_parser("check-storage")
    heartbeat = commands.add_parser("heartbeat")
    heartbeat.add_argument("--role", choices=("worker", "beat"), required=True)
    manifest = commands.add_parser("manifest")
    manifest.set_defaults(command="manifest")
    run = commands.add_parser("run")
    run.add_argument("--role", choices=("worker", "beat"), required=True)
    run.add_argument("--node", required=True)
    run.add_argument("--queues", required=True)
    run.add_argument("child", nargs=argparse.REMAINDER)
    audit_parser = commands.add_parser("audit")
    audit_parser.add_argument("--compare", action="append", default=[])
    audit_parser.add_argument("--expect-revision")
    audit_parser.add_argument("--token-check", action="store_true")
    audit_parser.add_argument("--source-url")
    snapshot = commands.add_parser("snapshot")
    snapshot.add_argument("source")
    snapshot.add_argument("target")
    inspect = commands.add_parser("inspect")
    inspect.add_argument("path")
    inspect.add_argument("--trusted-local-state", action="store_true", required=True)
    probe = commands.add_parser("probe")
    probe.add_argument("--queue", action="append", required=True)
    args = parser.parse_args()
    try:
        if args.command == "snapshot":
            snapshot_schedule(args.source, args.target)
            print("Schedule snapshot created; no tasks started")
        elif args.command == "inspect":
            print(json.dumps(inspect_schedule(args.path), sort_keys=True))
        elif args.command == "check":
            print(json.dumps(check_runtime(), sort_keys=True, default=str))
        elif args.command == "check-identity":
            print(json.dumps(check_identity_configuration(), sort_keys=True))
        elif args.command == "check-storage":
            print(json.dumps(check_storage(), sort_keys=True))
        elif args.command == "heartbeat":
            import django
            from django.core.cache import cache

            django.setup()
            status = cache.get(f"project-jobs:heartbeat:{args.role}") or {}
            return 0 if status.get("ready") is True else 1
        elif args.command == "manifest":
            import django

            django.setup()
            print(json.dumps(runtime_manifest(), sort_keys=True))
        elif args.command == "run":
            child = args.child[1:] if args.child[:1] == ["--"] else args.child
            return supervise(args.role, args.node, args.queues.split(","), child)
        elif args.command == "audit":
            result = audit(args.compare, args.expect_revision, args.token_check, args.source_url)
            print(json.dumps(result, sort_keys=True))
            return 0 if result["aligned"] else 1
        else:
            probe_queues(args.queue)
    except Exception as exc:
        # External failures can contain passwords, tokens, URLs and payloads.
        safe_codes = {
            "FEISHU_ALLOWED_TENANT_KEYS_invalid",
            "FEISHU_CLIENT_ID_invalid",
            "project_app_configuration_missing",
            "output_sync_task_not_registered",
            "output_sync_queue_not_consumed",
            "database_unavailable",
            "redis_unavailable",
            "cache_unavailable",
            "runtime_revision_missing",
            "child_command_missing",
            "project_app_token_check_failed",
            "project_app_config_invalid",
            "worker_exited_before_ready",
            "worker_ready_timeout",
            "tos_config_invalid",
            "file_storage_config_invalid",
            "file_storage_credentials_missing",
            "file_storage_profile_changed",
            "file_storage_backend_unsupported",
            "file_storage_location_invalid",
            "file_storage_legacy_unresolved",
            "file_storage_scratch_unavailable",
            "file_storage_local_unavailable",
        }
        reason = str(exc) if str(exc) in safe_codes else type(exc).__name__
        print(f"runtime_check_failed:{reason}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
