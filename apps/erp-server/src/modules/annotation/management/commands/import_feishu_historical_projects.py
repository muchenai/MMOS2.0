"""Import historical customers and projects from the MMOS v1.0 Feishu Bitable."""

from __future__ import annotations

import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from modules.annotation.use_cases.feishu_historical_import import (
    DEFAULT_APP_TOKEN,
    DEFAULT_CUSTOMER_TABLE_ID,
    DEFAULT_PROJECT_TABLE_ID,
    DEFAULT_SOURCE_LABEL,
    DEFAULT_SOURCE_URL,
    apply_import_plan,
    build_import_plan,
    fetch_feishu_snapshot,
    write_plan_reports,
)


class Command(BaseCommand):
    help = "Preview or atomically import historical customers and projects from Feishu Bitable."

    def add_arguments(self, parser):
        parser.add_argument(
            "--fetch-snapshot",
            dest="fetch_snapshot",
            default="",
            help="Fetch Feishu Bitable tables and write frozen JSON snapshot to this file path.",
        )
        parser.add_argument(
            "--snapshot-file",
            dest="snapshot_file",
            default="",
            help="Read previously frozen Feishu snapshot JSON file instead of querying Feishu API.",
        )
        parser.add_argument(
            "--report-dir",
            dest="report_dir",
            default="",
            help="Directory to write preview_summary.json and CSV exception/warning reports.",
        )
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Apply the import atomically. Without --apply, runs in read-only dry-run mode.",
        )
        parser.add_argument(
            "--actor-user-id",
            type=int,
            default=None,
            help="Active operator User ID recorded in audit and import batch (for --apply).",
        )
        parser.add_argument(
            "--idempotency-key",
            default="",
            help="Unique idempotency key for --apply.",
        )
        parser.add_argument("--app-token", default=DEFAULT_APP_TOKEN)
        parser.add_argument("--customer-table-id", default=DEFAULT_CUSTOMER_TABLE_ID)
        parser.add_argument("--project-table-id", default=DEFAULT_PROJECT_TABLE_ID)
        parser.add_argument("--source-url", default=DEFAULT_SOURCE_URL)
        parser.add_argument("--source-label", default=DEFAULT_SOURCE_LABEL)

    def handle(self, *args, **options):
        snapshot_path = options["snapshot_file"]
        fetch_path = options["fetch_snapshot"]

        if snapshot_path and fetch_path:
            raise CommandError("Specify either --snapshot-file or --fetch-snapshot, not both.")

        if snapshot_path:
            snapshot = json.loads(Path(snapshot_path).read_text(encoding="utf-8"))
        else:
            snapshot = fetch_feishu_snapshot(
                app_token=options["app_token"],
                customer_table_id=options["customer_table_id"],
                project_table_id=options["project_table_id"],
                source_url=options["source_url"],
                source_label=options["source_label"],
            )
            if fetch_path:
                target = Path(fetch_path)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                self.stderr.write(f"Saved frozen snapshot to {target}")

        plan = build_import_plan(snapshot)
        reports: dict[str, str] = {}
        if options["report_dir"]:
            reports = write_plan_reports(plan, Path(options["report_dir"]))

        if not options["apply"]:
            output = {
                "mode": "dry_run",
                "summary": plan.summary(),
                "reports": reports,
            }
            self.stdout.write(json.dumps(output, ensure_ascii=False, indent=2))
            return

        actor_id = options["actor_user_id"]
        if not actor_id:
            raise CommandError("--actor-user-id is required when --apply is specified.")
        idempotency_key = (options["idempotency_key"] or "").strip()
        if not idempotency_key:
            raise CommandError("--idempotency-key is required when --apply is specified.")

        actor = get_user_model().objects.filter(pk=actor_id, is_active=True).first()
        if actor is None:
            raise CommandError(f"Active user id={actor_id} not found.")

        applied = apply_import_plan(plan, actor=actor, idempotency_key=idempotency_key)
        output = {
            "mode": "apply",
            "replayed": applied["replayed"],
            "batch_id": applied["batch_id"],
            "result": applied["result"],
            "reports": reports,
        }
        self.stdout.write(json.dumps(output, ensure_ascii=False, indent=2))
