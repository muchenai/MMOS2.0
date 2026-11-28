"""Capture, interrupt/resume, and rehearse only in an owned isolated database."""

import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
from django.core.management import BaseCommand, CommandError
from django.db import connections
from django.utils import timezone
from psycopg import sql

from modules.hr.use_cases.upgrade_precheck import (
    capture_inventory,
    compare_inventories,
    new_snapshot_key,
    pg_tool,
    protect_directory,
    write_json,
)


class Command(BaseCommand):
    help = "2.8.1 §22 controlled snapshot and isolated migration rehearsal."

    def add_arguments(self, parser):
        parser.add_argument("--output")
        parser.add_argument("--resume")
        parser.add_argument("--pg-container")
        parser.add_argument("--stop-after", choices=["capture", "restore"])
        parser.add_argument("--code-version", required=True)
        parser.add_argument("--confirmed-scope", required=True)

    def handle(self, *args, **options):
        if bool(options["output"]) == bool(options["resume"]):
            raise CommandError("Provide exactly one of --output or --resume")
        config = dict(connections["default"].settings_dict)
        connect = dict(
            host=config["HOST"],
            port=config["PORT"],
            dbname=config["NAME"],
            user=config["USER"],
            password=config["PASSWORD"],
            connect_timeout=5,
        )
        container = options["pg_container"]
        if options["resume"]:
            folder = Path(options["resume"]).resolve(strict=True)
            manifest = json.loads((folder / "manifest.json").read_text(encoding="utf8"))
            if manifest["source_fingerprint"] != self._source_fingerprint(config):
                raise CommandError(
                    "Source identity changed. Resume requires the original source connection."
                )
            if (
                manifest["code_version"] != options["code_version"]
                or manifest["confirmed_scope"] != options["confirmed_scope"]
            ):
                raise CommandError(
                    "Code version or confirmed scope changed. Start a new rehearsal."
                )
            if (
                hashlib.sha256((folder / "source.dump").read_bytes()).hexdigest()
                != manifest["backup_sha256"]
            ):
                raise CommandError("Controlled snapshot digest mismatch")
            manifest["history"].append(
                {"event": "resumed", "at": timezone.now().isoformat(), "from": manifest["phase"]}
            )
        else:
            folder = protect_directory(options["output"])
            manifest = {
                "format": 1,
                "run_id": uuid.uuid4().hex,
                "code_version": options["code_version"],
                "confirmed_scope": options["confirmed_scope"],
                "source_fingerprint": self._source_fingerprint(config),
                "snapshot_key": new_snapshot_key(),
                "phase": "CAPTURING",
                "history": [{"event": "started", "at": timezone.now().isoformat()}],
            }
            write_json(folder / "manifest.json", manifest)
            with psycopg.connect(**connect) as source:
                source.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                snapshot = source.execute("SELECT pg_export_snapshot()").fetchone()[0]
                before = capture_inventory(source, bytes.fromhex(manifest["snapshot_key"]))
                pg_tool(
                    "pg_dump",
                    config,
                    container=container,
                    extra=["--format=custom", "--no-owner", "--no-acl", f"--snapshot={snapshot}"],
                    output_file=folder / "source.dump",
                )
            write_json(folder / "before.json", before)
            manifest["backup_sha256"] = hashlib.sha256(
                (folder / "source.dump").read_bytes()
            ).hexdigest()
            manifest["phase"] = "CAPTURED"
            self._save(folder, manifest, "captured")
        if options["stop_after"] == "capture" and manifest["phase"] == "CAPTURED":
            self._save(folder, manifest, "interrupted_after_capture")
            return
        name = "mmos_upgrade_" + manifest["run_id"]
        if not re.fullmatch(r"mmos_upgrade_[0-9a-f]{32}", name) or name == config["NAME"]:
            raise CommandError("Invalid isolated database identity")
        marker = "mmos_upgrade:" + manifest["run_id"]
        admin = {**connect, "dbname": "postgres"}
        with psycopg.connect(**admin, autocommit=True) as owner:
            existing = owner.execute(
                "SELECT shobj_description(oid, %s) FROM pg_database WHERE datname=%s",
                ["pg_database", name],
            ).fetchone()
            if existing is None:
                owner.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
                owner.execute(
                    sql.SQL("COMMENT ON DATABASE {} IS {}").format(
                        sql.Identifier(name), sql.Literal(marker)
                    )
                )
            elif existing[0] != marker:
                raise CommandError("Isolated target is not owned by this run")
        target_config = {**config, "NAME": name}
        before = json.loads((folder / "before.json").read_text(encoding="utf8"))
        if manifest["phase"] == "CAPTURED":
            with psycopg.connect(**{**connect, "dbname": name}) as restored:
                has_tables = restored.execute(
                    "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
                    "WHERE table_schema='public')"
                ).fetchone()[0]
                if has_tables:
                    current = capture_inventory(
                        restored, bytes.fromhex(manifest["snapshot_key"]), baseline=before["tables"]
                    )
                    if (
                        compare_inventories(before, current)["differences"]
                        or current["migrations"] != before["migrations"]
                        or set(current["tables"]) != set(before["tables"])
                    ):
                        raise CommandError(
                            "Isolated restore differs from the snapshot. Preserve it for review."
                        )
            if not has_tables:
                pg_tool(
                    "pg_restore",
                    target_config,
                    container=container,
                    extra=["--no-owner", "--no-acl", "--single-transaction", "--exit-on-error"],
                    input_file=folder / "source.dump",
                )
            manifest["phase"] = "RESTORED"
            self._save(folder, manifest, "restored_to_isolated_database")
        if options["stop_after"] == "restore" and manifest["phase"] == "RESTORED":
            self._save(folder, manifest, "interrupted_after_restore")
            return
        before = json.loads((folder / "before.json").read_text(encoding="utf8"))
        # Use an isolated process whose DEFAULT connection is the clone. Historical
        # RunPython operations that omit .using(alias) must never reach the source.
        manifest["phase"] = "MIGRATING"
        self._save(folder, manifest, "migration_started")
        env = {
            **os.environ,
            "MMOS_UPGRADE_DATABASE": name,
            "POSTGRES_HOST": config["HOST"],
            "POSTGRES_PORT": str(config["PORT"]),
            "POSTGRES_USER": config["USER"],
            "POSTGRES_PASSWORD": config["PASSWORD"],
            "POSTGRES_DB": name,
            "DJANGO_SETTINGS_MODULE": "erp_server.settings.upgrade_rehearsal",
        }
        try:
            process = subprocess.run(
                [sys.executable, "-m", "django", "migrate", "--noinput", "--verbosity=0"],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=600,
            )
        except subprocess.TimeoutExpired:
            write_json(
                folder / "migration-result.json",
                {"state": "TIMED_OUT", "at": timezone.now().isoformat()},
            )
            self._save(folder, manifest, "migration_timed_out")
            raise CommandError(
                "Isolated migration timed out. Resume with the same snapshot."
            ) from None
        write_json(
            folder / "migration-result.json",
            {"exit_status": process.returncode, "at": timezone.now().isoformat()},
        )
        if process.returncode:
            self._save(folder, manifest, "migration_interrupted")
            raise CommandError("Isolated migration interrupted. Resume with the same snapshot.")
        with psycopg.connect(**{**connect, "dbname": name}) as target:
            after = capture_inventory(
                target, bytes.fromhex(manifest["snapshot_key"]), baseline=before["tables"]
            )
        write_json(folder / "after.json", after)
        comparison = compare_inventories(before, after)
        write_json(folder / "comparison.json", comparison)
        manifest["phase"] = "COMPARED"
        manifest["isolated_database"] = name
        manifest["comparison_state"] = comparison["state"]
        self._save(folder, manifest, "migration_and_comparison_completed")
        self.stdout.write(f"{comparison['state']} | {folder / 'comparison.json'}")

    def _save(self, folder, manifest, event):
        manifest["history"].append({"event": event, "at": timezone.now().isoformat()})
        write_json(folder / "manifest.json", manifest)

    def _source_fingerprint(self, config):
        return hashlib.sha256(
            json.dumps([config[key] for key in ("HOST", "PORT", "NAME", "USER")]).encode()
        ).hexdigest()
