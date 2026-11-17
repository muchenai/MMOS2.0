"""旧停用资料影响清单：只读，不恢复账号、不修改授权。"""

import json

from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from modules.hr.models import EmploymentAssignment
from modules.iam.models import AuthorizationBinding, PermissionScope, User
from modules.organization.models import Organization, Position


class Command(BaseCommand):
    help = "只读列出旧停用组织/岗位及其当前任职关联，不修改账号或权限"

    def handle(self, *args, **options):
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                org_marker = any(
                    c.name == "assignment_access_preserved"
                    for c in connection.introspection.get_table_description(
                        cursor, Organization._meta.db_table
                    )
                )
                pos_marker = any(
                    c.name == "assignment_access_preserved"
                    for c in connection.introspection.get_table_description(
                        cursor, Position._meta.db_table
                    )
                )
            org_fields = ["pk", "organization_name", "organization_type", "parent_id", "status"]
            pos_fields = ["pk", "position_name", "status"]
            if org_marker:
                org_fields.append("assignment_access_preserved")
            if pos_marker:
                pos_fields.append("assignment_access_preserved")
            departments = {r["pk"]: r for r in Organization.objects.values(*org_fields)}
            positions = {r["pk"]: r for r in Position.objects.values(*pos_fields)}
            held_departments = [
                r
                for r in departments.values()
                if r["organization_type"] == "DEPARTMENT"
                and r["status"] != "ACTIVE"
                and not r.get("assignment_access_preserved", False)
            ]
            held_positions = [
                r
                for r in positions.values()
                if r["status"] != "ACTIVE" and not r.get("assignment_access_preserved", False)
            ]
            dept_ids = {r["pk"] for r in held_departments}
            pos_ids = {r["pk"] for r in held_positions}
            today = timezone.localdate()
            current = EmploymentAssignment.objects.filter(
                is_primary=True, status="ACTIVE", effective_from__lte=today
            ).filter(Q(effective_to__isnull=True) | Q(effective_to__gt=today))
            affected = []
            for row in current.values("pk", "person_id", "organization_id", "position_id"):
                chain = set()
                node = row["organization_id"]
                while node and node not in chain:
                    chain.add(node)
                    node = departments.get(node, {}).get("parent_id")
                if chain & dept_ids or row["position_id"] in pos_ids:
                    affected.append(row)
            result = {
                "read_only": True,
                "changes_applied": False,
                "protection_marker_exists": {"department": org_marker, "position": pos_marker},
                "held_departments": held_departments,
                "held_positions": held_positions,
                "affected_assignments": affected,
                "account_count": User.objects.count(),
                "authorization_binding_count": AuthorizationBinding.objects.count(),
                "permission_scope_count": PermissionScope.objects.count(),
            }
            self.stdout.write(json.dumps(result, ensure_ascii=False, default=str))
