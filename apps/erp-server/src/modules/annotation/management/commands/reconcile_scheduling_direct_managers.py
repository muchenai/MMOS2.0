"""上线前存量一线交付人员调配所属 PM 与人员主库直属经理基线对账与受控对齐命令。"""

import json

from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder

from modules.annotation.services import reconcile_scheduling_direct_managers
from modules.iam.models import User


class Command(BaseCommand):
    help = (
        "对账在职一线交付人员当前项目调配归属 PM 与人员主库直属经理"
        "（默认只读 --dry-run，加 --apply 执行受控对齐）。"
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply",
            action="store_true",
            help="对无歧义且主库校验通过的一线交付人员执行直属经理与主任职基线对齐（默认不写库）。",
        )
        parser.add_argument(
            "--effective-date",
            type=str,
            default=None,
            help="新任职分段与管理期间的生效业务日（YYYY-MM-DD，默认当天）。",
        )
        parser.add_argument(
            "--actor",
            type=str,
            default=None,
            help="执行 --apply 时必填：经办管理员用户名或用户ID，用于写入审计与管理期间确认人。",
        )

    def handle(self, *args, **options):
        apply_mode = bool(options["apply"])
        raw_actor = (options.get("actor") or "").strip()
        actor = None
        if raw_actor:
            qs = User.objects.filter(is_active=True, is_integration_principal=False)
            actor = (
                qs.filter(pk=int(raw_actor)).first()
                if raw_actor.isdigit()
                else qs.filter(username=raw_actor).first()
            )
            if actor is None:
                raise CommandError(f"未找到有效操作人账号：{raw_actor}")
        elif apply_mode:
            raise CommandError("执行 --apply 时必须通过 --actor 指定有效操作人账号或用户ID。")
        result = reconcile_scheduling_direct_managers(
            apply=apply_mode,
            effective_date=options["effective_date"],
            actor=actor,
        )
        self.stdout.write(json.dumps(result, ensure_ascii=False, cls=DjangoJSONEncoder))
