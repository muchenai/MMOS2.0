"""Reconcile / backfill MMOS 2.0 projects to Feishu 1.0 Project Master Bitable.

Defaults to --dry-run (strictly read-only). Pass --apply to execute writes.
"""

from __future__ import annotations

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from modules.annotation.models import Project, ProjectFeishuMasterSync, ProjectOrigin
from modules.annotation.services import sync_project_to_feishu_master
from modules.integration.services import (
    ProjectMasterSyncError,
    fetch_project_master_remote_index,
    lookup_project_master_remote_match,
)


class Command(BaseCommand):
    help = "将 MMOS 2.0 存量项目对账/补齐至飞书 1.0 项目主库（默认 --dry-run 只读核对）。"

    def add_arguments(self, parser):
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument(
            "--dry-run",
            action="store_true",
            default=False,
            help="只读核对并输出待新建/待绑定去重/已同步/跳过统计（默认模式）",
        )
        mode.add_argument(
            "--apply",
            action="store_true",
            default=False,
            help="实际执行向飞书 1.0 项目主库的同步写入",
        )
        parser.add_argument("--project-id", type=int, default=None, help="仅处理指定 project_id")
        parser.add_argument("--project-code", type=str, default="", help="仅处理指定项目编号")
        parser.add_argument(
            "--origin",
            choices=("NATIVE", "ALL"),
            default="NATIVE",
            help="筛选项目来源（默认 NATIVE，可选 ALL 包含历史导入项目）",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            default=False,
            help="忽略 payload hash 短路，强制刷新已同步记录",
        )

    def handle(self, *args, **options):
        apply_mode = bool(options["apply"])
        project_id = options["project_id"]
        project_code = (options["project_code"] or "").strip()
        origin = options["origin"]
        force = bool(options["force"])

        qs = Project.objects.select_related("customer", "parent").order_by("project_id")
        if project_id is not None:
            qs = qs.filter(project_id=project_id)
        if project_code:
            qs = qs.filter(project_code=project_code)
        if origin == "NATIVE" and project_id is None and not project_code:
            qs = qs.filter(project_origin=ProjectOrigin.NATIVE)

        projects = list(qs)
        if not projects:
            self.stdout.write("未匹配到任何项目。")
            return

        if not apply_mode:
            self._run_dry_run(projects)
            return

        if not getattr(settings, "FEISHU_PROJECT_MASTER_WRITE_ENABLED", False):
            raise CommandError(
                "FEISHU_PROJECT_MASTER_WRITE_ENABLED 未开启，拒绝执行 --apply 写入。"
            )

        counts = {
            "created": 0,
            "updated": 0,
            "unchanged": 0,
            "recreated": 0,
            "failed": 0,
            "skipped": 0,
        }
        for project in projects:
            res = sync_project_to_feishu_master(project.project_id, force=force)
            action = res.get("action", "")
            if res["status"] == ProjectFeishuMasterSync.Status.FAILED:
                counts["failed"] += 1
                self.stderr.write(
                    f"[FAILED] project_id={project.project_id} code={project.project_code} "
                    f"err={res.get('error_code')}: {res.get('error_message')}"
                )
            elif res["status"] == ProjectFeishuMasterSync.Status.SKIPPED:
                counts["skipped"] += 1
            elif action == "created":
                counts["created"] += 1
            elif action == "unchanged":
                counts["unchanged"] += 1
            elif action == "recreated":
                counts["recreated"] += 1
            else:
                counts["updated"] += 1

        self.stdout.write(
            "APPLY SUMMARY: "
            f"total={len(projects)} created={counts['created']} updated={counts['updated']} "
            f"unchanged={counts['unchanged']} recreated={counts['recreated']} "
            f"failed={counts['failed']} skipped={counts['skipped']}"
        )

    def _run_dry_run(self, projects: list[Project]) -> None:
        sync_by_pid = {
            row.project_id: row
            for row in ProjectFeishuMasterSync.objects.filter(
                project_id__in=[p.project_id for p in projects]
            )
        }
        try:
            remote_index = fetch_project_master_remote_index()
        except ProjectMasterSyncError as exc:
            raise CommandError(f"只读拉取飞书 1.0 项目主库失败：{exc.message}") from None

        counts = {
            "already_synced": 0,
            "bind_existing": 0,
            "to_create": 0,
            "skipped": 0,
        }
        for project in projects:
            code = (project.project_code or "").strip()
            name = (project.project_name or "").strip()
            if not code or not name:
                counts["skipped"] += 1
                self.stdout.write(f"[SKIP] project_id={project.project_id} 缺少项目编号或名称")
                continue

            sync_row = sync_by_pid.get(project.project_id)
            if sync_row and sync_row.external_record_id:
                counts["already_synced"] += 1
                self.stdout.write(
                    f"[SYNCED] project_id={project.project_id} code={code} "
                    f"record_id={sync_row.external_record_id} status={sync_row.status}"
                )
                continue

            if project.project_origin == ProjectOrigin.HISTORICAL_IMPORT:
                row_key = str(
                    (project.historical_import_metadata or {}).get("row_key") or ""
                ).strip()
                if row_key:
                    counts["bind_existing"] += 1
                    self.stdout.write(
                        f"[BIND_HISTORICAL] project_id={project.project_id} code={code} "
                        f"row_key={row_key}"
                    )
                    continue

            remote_hit = lookup_project_master_remote_match(
                remote_index, project_code=code, project_name=name
            )
            if remote_hit is not None:
                counts["bind_existing"] += 1
                self.stdout.write(
                    f"[BIND_REMOTE:{remote_hit['matched_by']}] project_id={project.project_id} "
                    f"code={code} record_id={remote_hit['record_id']}"
                )
            else:
                counts["to_create"] += 1
                self.stdout.write(
                    f"[CREATE] project_id={project.project_id} code={code} name={name}"
                )

        self.stdout.write(
            "DRY-RUN SUMMARY: "
            f"total={len(projects)} to_create={counts['to_create']} "
            f"bind_existing={counts['bind_existing']} already_synced={counts['already_synced']} "
            f"skipped={counts['skipped']}"
        )
