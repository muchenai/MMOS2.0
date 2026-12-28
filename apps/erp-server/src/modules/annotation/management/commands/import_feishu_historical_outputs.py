"""Import historical internal & external output records from the MMOS v1.0 Feishu Bitable."""

from __future__ import annotations

import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from modules.annotation.use_cases.feishu_historical_output_import import (
    DEFAULT_APP_TOKEN,
    DEFAULT_EXTERNAL_SOURCE_URL,
    DEFAULT_EXTERNAL_TABLE_ID,
    DEFAULT_INTERNAL_SOURCE_URL,
    DEFAULT_INTERNAL_TABLE_ID,
    apply_historical_output_plan,
    build_historical_output_plan,
    fetch_feishu_output_snapshot,
    write_historical_output_reports,
)


class Command(BaseCommand):
    help = (
        "Preview or atomically import historical internal and external outputs from Feishu Bitable."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--fetch-snapshot",
            dest="fetch_snapshot",
            default="",
            help="Fetch Feishu Bitable output tables and write frozen JSON snapshot to this path.",
        )
        parser.add_argument(
            "--snapshot-file",
            dest="snapshot_file",
            default="",
            help=(
                "Read previously frozen Feishu output snapshot JSON instead of querying Feishu API."
            ),
        )
        parser.add_argument(
            "--report-dir",
            dest="report_dir",
            default="",
            help="Directory to write preview_summary.json and CSV exception reports.",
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
        parser.add_argument("--internal-table-id", default=DEFAULT_INTERNAL_TABLE_ID)
        parser.add_argument("--external-table-id", default=DEFAULT_EXTERNAL_TABLE_ID)
        parser.add_argument("--internal-source-url", default=DEFAULT_INTERNAL_SOURCE_URL)
        parser.add_argument("--external-source-url", default=DEFAULT_EXTERNAL_SOURCE_URL)

    def handle(self, *args, **options):
        snapshot_path = options["snapshot_file"]
        fetch_path = options["fetch_snapshot"]

        if snapshot_path and fetch_path:
            raise CommandError("Specify either --snapshot-file or --fetch-snapshot, not both.")

        def _progress(table_id: str, page: int, count: int, total: int | None) -> None:
            total_text = f"/{total}" if total is not None else ""
            self.stderr.write(f"[feishu] {table_id} page {page}: {count}{total_text} rows")

        if snapshot_path:
            snapshot = json.loads(Path(snapshot_path).read_text(encoding="utf-8"))
        else:
            snapshot = fetch_feishu_output_snapshot(
                app_token=options["app_token"],
                internal_table_id=options["internal_table_id"],
                external_table_id=options["external_table_id"],
                internal_source_url=options["internal_source_url"],
                external_source_url=options["external_source_url"],
                progress_cb=_progress,
            )
            if fetch_path:
                target = Path(fetch_path)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
                self.stderr.write(f"Saved frozen snapshot to {target}")

        plan = build_historical_output_plan(snapshot)
        reports: dict[str, str] = {}
        if options["report_dir"]:
            reports = write_historical_output_reports(plan, Path(options["report_dir"]))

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

        preview_conflicts = len(plan.work_type_conflicts)
        applied = apply_historical_output_plan(plan, actor=actor, idempotency_key=idempotency_key)
        if options["report_dir"] and len(plan.work_type_conflicts) != preview_conflicts:
            reports = write_historical_output_reports(plan, Path(options["report_dir"]))
        output = {
            "mode": "apply",
            **applied,
            "reports": reports,
        }
        self.stdout.write(json.dumps(output, ensure_ascii=False, indent=2))
