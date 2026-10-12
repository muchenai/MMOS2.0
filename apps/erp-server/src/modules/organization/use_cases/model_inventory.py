"""升级前的本地只读诊断；只返回白名单字段，不推断或修补业务事实。"""

from collections import defaultdict

from django.apps import apps
from django.db import connection, transaction
from django.db.migrations.exceptions import InconsistentMigrationHistory
from django.db.migrations.loader import MigrationLoader
from django.utils import timezone

from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import (
    AuthorizationBinding,
    BusinessPermissionCutover,
    DataScopeRule,
    FeishuIdentity,
    LoginGrant,
    PermissionScope,
    ProjectAuthorizationPolicy,
    UserPersonLink,
)

from ..models import FeishuDepartmentMapping, Organization, Position

_PROJECTION_FIELDS = (
    "organization_id",
    "position_id",
    "manager_id",
    "employment_type",
    "job_level",
)


def _rows(model, *fields):
    return list(model.objects.order_by(model._meta.pk.name).values(*fields))


def _migration_inventory():
    loader = MigrationLoader(connection)
    applied = set(loader.applied_migrations)
    known = set(loader.disk_migrations)
    pending = sorted(known - applied)
    unknown = sorted(applied - known - set(loader.replacements))
    inconsistent = False
    try:
        loader.check_consistent_history(connection)
    except InconsistentMigrationHistory:
        inconsistent = True
    old_organization_migration_applied = (
        "organization",
        "0002_company_positions_and_permission",
    ) in applied
    return {
        "applied": sorted(applied),
        "code_leaf_nodes": sorted(loader.graph.leaf_nodes()),
        "pending": pending,
        "unknown_applied": unknown,
        "inconsistent_history": inconsistent,
        "old_organization_migration_applied": old_organization_migration_applied,
        "requires_review": bool(pending or unknown or inconsistent),
        "safe_for_model_queries": not (
            pending or inconsistent or old_organization_migration_applied
        ),
    }


def _missing_model_columns(cursor):
    """未知迁移不能放行升级；只读采集前额外核对当前 ORM 所需的实际列。"""
    cursor.execute(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE table_schema = current_schema()"
    )
    columns = defaultdict(set)
    for table, column in cursor.fetchall():
        columns[table].add(column)
    missing = []
    for model in apps.get_models(include_auto_created=True):
        for field in model._meta.local_concrete_fields:
            if field.column not in columns[model._meta.db_table]:
                missing.append({"table": model._meta.db_table, "column": field.column})
    return missing


def _structure_inventory():
    organizations = _rows(
        Organization,
        "organization_id",
        "organization_code",
        "organization_name",
        "parent_id",
        "organization_type",
        "status",
    )
    positions = _rows(
        Position, "position_id", "position_code", "position_name", "organization_id", "status"
    )
    by_id = {row["organization_id"]: row for row in organizations}
    cycles = set()
    candidates = {}
    for row in organizations:
        trail, seen, companies = [], {}, []
        current = row["organization_id"]
        while current in by_id:
            if current in seen:
                cycles.add(tuple(sorted(trail[seen[current] :])))
                break
            seen[current] = len(trail)
            trail.append(current)
            node = by_id[current]
            if node["organization_type"] == "COMPANY":
                companies.append(current)
            current = node["parent_id"]
        candidates[row["organization_id"]] = (
            companies[0] if len(companies) == 1 and current not in seen else None
        )
    names = defaultdict(list)
    for row in positions:
        names[row["position_name"]].append(row["position_id"])
    departments = [row for row in organizations if row["organization_type"] == "DEPARTMENT"]
    return {
        "organizations": organizations,
        "companies": [row for row in organizations if row["organization_type"] == "COMPANY"],
        "positions": positions,
        # 祖先仍只是候选；归属缺失以已扩展的明确外键为准。
        "departments_without_company": list(
            Organization.objects.filter(organization_type="DEPARTMENT", company__isnull=True)
            .order_by("pk")
            .values_list("pk", flat=True)
        ),
        "positions_without_company": list(
            Position.objects.filter(company__isnull=True)
            .order_by("pk")
            .values_list("pk", flat=True)
        ),
        "department_cycles": sorted(cycles),
        "unknown_organization_types": [
            row["organization_id"]
            for row in organizations
            if row["organization_type"] not in {"COMPANY", "DEPARTMENT"}
        ],
        "ownership_candidates": {
            "departments": [
                {
                    "department_id": row["organization_id"],
                    "candidate_company_id": candidates[row["organization_id"]],
                }
                for row in departments
            ],
            "positions": [
                {
                    "position_id": row["position_id"],
                    "candidate_company_id": candidates.get(row["organization_id"]),
                }
                for row in positions
            ],
        },
        "duplicate_position_names": [
            {"position_name": name, "position_ids": ids}
            for name, ids in sorted(names.items())
            if len(ids) > 1
        ],
    }


def _assignment_inventory():
    people = _rows(
        Person, "person_id", "status", "person_type", "employment_status", *_PROJECTION_FIELDS
    )
    assignments = _rows(
        EmploymentAssignment,
        "assignment_id",
        "person_id",
        "is_primary",
        "status",
        "effective_from",
        "effective_to",
        *_PROJECTION_FIELDS,
    )
    current = defaultdict(list)
    invalid_periods, future_open = [], []
    today = timezone.localdate()
    for row in assignments:
        if row["effective_to"] is not None and row["effective_to"] < row["effective_from"]:
            invalid_periods.append(row["assignment_id"])
        if row["is_primary"] and row["status"] == "ACTIVE" and row["effective_to"] is None:
            current[row["person_id"]].append(row)
            if row["effective_from"] > today:
                future_open.append(row["assignment_id"])
    conflicts = []
    for person in people:
        for assignment in current[person["person_id"]]:
            fields = [key for key in _PROJECTION_FIELDS if person[key] != assignment[key]]
            if fields:
                conflicts.append(
                    {
                        "person_id": person["person_id"],
                        "assignment_id": assignment["assignment_id"],
                        "fields": fields,
                    }
                )
    # 不输出姓名、工号及其他人员文本；保留 ID、关联和状态供人工追溯。
    return {
        "people": [
            {
                key: value
                for key, value in row.items()
                if key not in {"employment_type", "job_level"}
            }
            for row in people
        ],
        "assignments": [
            {
                key: value.isoformat() if hasattr(value, "isoformat") else value
                for key, value in row.items()
                if key not in {"employment_type", "job_level"}
            }
            for row in assignments
        ],
        "people_without_current_primary_assignment": [
            row["person_id"] for row in people if not current[row["person_id"]]
        ],
        "assignment_projection_conflicts": conflicts,
        "multiple_current_primary_assignments": [
            {"person_id": key, "assignment_ids": [row["assignment_id"] for row in rows]}
            for key, rows in sorted(current.items())
            if len(rows) > 1
        ],
        "invalid_assignment_periods": invalid_periods,
        "future_open_primary_assignments": future_open,
        "people_without_employee_no": list(
            Person.objects.filter(employee_no__isnull=True)
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        + list(Person.objects.filter(employee_no="").order_by("pk").values_list("pk", flat=True)),
    }


def _authorization_inventory():
    cutover = (
        BusinessPermissionCutover.objects.filter(pk=1).values("mode", "applied_revision").first()
    )
    scopes = []
    for row in PermissionScope.objects.order_by("pk").prefetch_related("departments", "people"):
        scopes.append(
            {
                "id": row.pk,
                "binding_id": row.binding_id,
                "person_id": row.person_id,
                "permission_id": row.permission_id,
                "effect": row.effect,
                "scope": row.scope,
                "is_active": row.is_active,
                "department_ids": sorted(item.pk for item in row.departments.all()),
                "person_ids": sorted(item.pk for item in row.people.all()),
            }
        )
    return {
        "mode": cutover["mode"] if cutover else "LEGACY",
        "persisted_cutover": cutover,
        "bindings": _rows(
            AuthorizationBinding,
            "id",
            "role_id",
            "target_type",
            "department_id",
            "position_id",
            "person_id",
            "include_descendants",
            "is_active",
        ),
        "scopes": scopes,
        "project_policies": _rows(ProjectAuthorizationPolicy, "id", "department_id", "role_id"),
        "legacy_scope_ids_requiring_manual_review": list(
            DataScopeRule.objects.order_by("pk").values_list("pk", flat=True)
        ),
    }


def _database_inventory(cursor):
    tables = sorted(connection.introspection.table_names(cursor))
    counts = {}
    for table in tables:
        cursor.execute(f"SELECT COUNT(*) FROM {connection.ops.quote_name(table)}")
        counts[table] = cursor.fetchone()[0]
    cursor.execute(
        "SELECT c.relname, k.conname, k.contype, pg_get_constraintdef(k.oid) "
        "FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = current_schema() ORDER BY c.relname, k.conname"
    )
    constraints = [
        {"table": table, "name": name, "type": kind, "definition": definition}
        for table, name, kind, definition in cursor.fetchall()
    ]
    return {"table_count": len(tables), "row_counts": counts, "constraints": constraints}


def _person_references():
    """跨模块只读关系盘点：仅取结构化 Person 外键及记录主键，不读业务正文。"""
    references = {}
    for model in apps.get_models():
        if model._meta.app_label in {"hr", "iam", "annotation", "payroll", "approval"}:
            fields = [
                field.attname
                for field in model._meta.fields
                if field.is_relation and field.related_model is Person
            ]
            if fields:
                references[model._meta.label] = _rows(model, model._meta.pk.attname, *fields)
    return references


def audit_organization_model():
    """仅限管理命令；拒绝外层事务，确保首条 SQL 建立独立一致的只读快照。"""
    if connection.vendor != "postgresql" or connection.in_atomic_block:
        raise ValueError("只读盘点必须在 PostgreSQL 独立事务中运行，不能嵌套在已有事务内。")
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cursor.execute(
            "SELECT current_database(), current_setting('server_version_num'), "
            "current_setting('transaction_read_only'), "
            "current_setting('transaction_isolation')"
        )
        name, version, read_only, isolation = cursor.fetchone()
        report = {
            "report_version": 1,
            "generated_at": timezone.now().isoformat(),
            "database": {
                "name": name,
                "major_version": int(version) // 10000,
                "read_only": read_only == "on",
                "isolation": isolation,
            },
            "ready_for_company_backfill": False,
            "requires_administrator_mapping_confirmation": True,
            "migrations": _migration_inventory(),
        }
        report["physical_schema"] = _database_inventory(cursor)
        report["missing_model_columns"] = _missing_model_columns(cursor)
        report["model_collection_available"] = (
            report["migrations"]["safe_for_model_queries"] and not report["missing_model_columns"]
        )
        if not report["model_collection_available"]:
            report["collection_status"] = "MIGRATION_REVIEW_REQUIRED"
            return report
        report.update(_structure_inventory())
        report.update(_assignment_inventory())
        report["authorization"] = _authorization_inventory()
        report["identity_dependencies"] = {
            "user_person_links": _rows(UserPersonLink, "id", "user_id", "person_id"),
            "feishu_identities": _rows(FeishuIdentity, "id", "user_id", "app_id", "is_active"),
            "login_grants": _rows(LoginGrant, "id", "user_id", "is_active"),
        }
        report["feishu_department_mappings"] = _rows(
            FeishuDepartmentMapping, "mapping_id", "organization_id", "tenant_key", "external_id"
        )
        report["person_references"] = _person_references()
        report["collection_status"] = (
            "MIGRATION_REVIEW_REQUIRED"
            if report["migrations"]["requires_review"]
            else "COLLECTED_REQUIRES_CONFIRMATION"
        )
        return report
