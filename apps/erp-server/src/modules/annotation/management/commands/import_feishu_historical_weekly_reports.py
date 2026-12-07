"""Import historical operating weekly reports from the MMOS v1.0 Feishu Bitable."""

from __future__ import annotations

import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from modules.annotation.use_cases.feishu_historical_output_import import DEFAULT_APP_TOKEN
from modules.annotation.use_cases.feishu_historical_weekly_report_import import (
    DEFAULT_WEEKLY_SOURCE_URL,
    DEFAULT_WEEKLY_TABLE_ID,
    apply_historical_weekly_report_plan,
    build_historical_weekly_report_plan,
    fetch_feishu_weekly_snapshot,
    write_historical_weekly_report_reports,
)


class Command(BaseCommand):
    help = "Preview or atomically import historical operating weekly reports from Feishu Bitable."

    def add_arguments(self, parser):
        parser.add_argument(
            "--fetch-snapshot",
            dest="fetch_snapshot",
            default="",
            help="Fetch Feishu Bitable weekly table and write frozen JSON snapshot to this path.",
        )
        parser.add_argument(
            "--snapshot-file",
            dest="snapshot_file",
            default="",
            help="Read previously frozen Feishu weekly snapshot JSON instead of querying API.",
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
            help="Active operator User ID recorded in audit, batch, and PM fallback.",
        )
        parser.add_argument(
            "--idempotency-key",
            default="",
            help="Unique idempotency key for --apply.",
        )
        parser.add_argument(
            "--skip-calculate",
            action="store_true",
            help="Skip synchronous calculate_report during --apply (leaves reports PENDING).",
        )
        parser.add_argument(
            "--sync-all-work-items",
            action="store_true",
            help="Create/sync ProjectWorkItem for every imported report (default: existing only).",
        )
        parser.add_argument(
            "--calc-batch-size",
            type=int,
            default=100,
            help="Batch size for ReportSourceReads synchronous calculation (default: 100).",
        )
        parser.add_argument(
            "--fill-blank-narrative",
            default="",
            help="Optional placeholder text for blank deviation/measures (default: empty string).",
        )
        parser.add_argument("--app-token", default=DEFAULT_APP_TOKEN)
        parser.add_argument("--table-id", default=DEFAULT_WEEKLY_TABLE_ID)
        parser.add_argument("--source-url", default=DEFAULT_WEEKLY_SOURCE_URL)

    def handle(self, *args, **options):
        snapshot_path = options["snapshot_file"]
        fetch_path = options["fetch_snapshot"]

        if snapshot_path and fetch_path:
            raise CommandError("Specify either --snapshot-file or --fetch-snapshot, not both.")

        def _fetch_progress(table_id: str, page: int, count: int, total: int | None) -> None:
            total_text = f"/{total}" if total is not None else ""
            self.stderr.write(f"[feishu] {table_id} page {page}: {count}{total_text} rows")

        def _calc_progress(stage: str, done: int, total: int) -> None:
            self.stderr.write(f"[{stage}] {done}/{total}")

        if snapshot_path:
            snapshot = json.loads(Path(snapshot_path).read_text(encoding="utf-8"))
        else:
            snapshot = fetch_feishu_weekly_snapshot(
                app_token=options["app_token"],
                table_id=options["table_id"],
                source_url=options["source_url"],
                progress_cb=_fetch_progress,
            )
            if fetch_path:
                target = Path(fetch_path)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
                self.stderr.write(f"Saved frozen snapshot to {target}")

        actor_id = options["actor_user_id"]
        plan = build_historical_weekly_report_plan(
            snapshot,
            fallback_actor_id=actor_id,
            fill_blank_narrative=options["fill_blank_narrative"],
        )
        reports: dict[str, str] = {}
        if options["report_dir"]:
            reports = write_historical_weekly_report_reports(plan, Path(options["report_dir"]))

        if not options["apply"]:
            output = {
                "mode": "dry_run",
                "summary": plan.summary(),
                "reports": reports,
            }
            self.stdout.write(json.dumps(output, ensure_ascii=False, indent=2))
            return

        if not actor_id:
            raise CommandError("--actor-user-id is required when --apply is specified.")
        idempotency_key = (options["idempotency_key"] or "").strip()
        if not idempotency_key:
            raise CommandError("--idempotency-key is required when --apply is specified.")

        actor = get_user_model().objects.filter(pk=actor_id, is_active=True).first()
        if actor is None:
            raise CommandError(f"Active user id={actor_id} not found.")

        applied = apply_historical_weekly_report_plan(
            plan,
            actor=actor,
            idempotency_key=idempotency_key,
            calculate=not options["skip_calculate"],
            sync_all_work_items=options["sync_all_work_items"],
            calc_batch_size=options["calc_batch_size"],
            progress_cb=_calc_progress,
        )
        output = {
            "mode": "apply",
            **applied,
            "reports": reports,
        }
        self.stdout.write(json.dumps(output, ensure_ascii=False, indent=2))
