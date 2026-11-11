"""迁移前只读检查：报告重名及待核对项，不修数据、不自动合并。"""

import json

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.models import Count
from django.db.models.functions import Trim

from modules.organization.models import Organization, Position


class Command(BaseCommand):
    help = "检查组织管理新约束的旧数据冲突，只读，不修改数据库"

    def handle(self, *args, **options):
        with connection.cursor() as cursor:
            org_columns = {
                c.name
                for c in connection.introspection.get_table_description(
                    cursor, Organization._meta.db_table
                )
            }
            position_columns = {
                c.name
                for c in connection.introspection.get_table_description(
                    cursor, Position._meta.db_table
                )
            }
        departments = Organization.objects.filter(
            organization_type="DEPARTMENT", company__isnull=False
        )
        if "deleted_at" in org_columns:
            departments = departments.filter(deleted_at__isnull=True)
        duplicates = list(
            departments.annotate(normalized=Trim("organization_name"))
            .values("company_id", "parent_id", "normalized")
            .annotate(count=Count("pk"))
            .filter(count__gt=1)
        )
        position_duplicates = []
        pending = Position.objects.count()
        if "department_id" in position_columns:
            positions = Position.objects.filter(department__isnull=False)
            if "deleted_at" in position_columns:
                positions = positions.filter(deleted_at__isnull=True)
            position_duplicates = list(
                positions.annotate(normalized=Trim("position_name"))
                .values("department_id", "normalized")
                .annotate(count=Count("pk"))
                .filter(count__gt=1)
            )
            pending = Position.objects.filter(department__isnull=True).count()
        report = {
            "department_duplicate_groups": duplicates,
            "position_duplicate_groups": position_duplicates,
            "positions_pending_department_confirmation": pending,
            "new_department_column_present": "department_id" in position_columns,
        }
        self.stdout.write(json.dumps(report, ensure_ascii=False))
        if duplicates or position_duplicates:
            raise CommandError("发现同级/同部门重名，先核对后迁移；本命令未改动任何资料")
