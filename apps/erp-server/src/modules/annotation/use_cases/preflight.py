"""Read-only preflight works both before and after V1 schema migrations."""

from django.db import connection
from django.db.models import Q

from .. import models
from ..project_status import PROJECT_STATUS_VALUES

JSON_DOWNSTREAM = (
    models.ProjectQuote,
    models.ProjectAcceptance,
    models.ProjectDailyOperation,
    models.ProjectRiskReview,
    models.ProjectDailyOutputSummary,
    models.ProjectCost,
    models.Procurement,
    models.ProcurementAcceptance,
    models.CompanyContract,
    models.ExpenseClaim,
    models.SupplierInvoice,
)


def downstream_blockers(project):
    # Historical JSON has no trustworthy FK/schema: never infer association from a name or
    # unchecked JSON ID. Any such row requires an explicit backfill before void is enabled.
    if any(model.objects.exists() for model in JSON_DOWNSTREAM):
        return True
    if models.ProjectTrial.objects.filter(Q(project=project) | Q(project__isnull=True)).exists():
        return True
    if any(
        getattr(project, relation).exists()
        for relation in ("members", "work_records", "receivables", "invoices", "payment_plans")
    ):
        return True
    return (
        models.ProjectMember.objects.filter(project__isnull=True).exists()
        or models.ProjectWorkRecord.objects.filter(
            Q(project__isnull=True) | Q(subproject_id=project.pk)
        ).exists()
    )


def preload_void_blockers(projects):
    """Batch the same conservative checks for a read-only list projection."""
    ids = [project.pk for project in projects]
    if not ids:
        return
    global_blocker = (
        any(model.objects.exists() for model in JSON_DOWNSTREAM)
        or models.ProjectTrial.objects.filter(project__isnull=True).exists()
        or models.ProjectMember.objects.filter(project__isnull=True).exists()
        or models.ProjectWorkRecord.objects.filter(project__isnull=True).exists()
    )
    blocked = set(ids) if global_blocker else set()
    if not global_blocker:
        for relation in ("members", "work_records", "receivables", "invoices", "payment_plans"):
            blocked.update(
                models.Project.objects.filter(
                    pk__in=ids, **{relation + "__isnull": False}
                ).values_list("pk", flat=True)
            )
        blocked.update(
            models.ProjectTrial.objects.filter(project_id__in=ids).values_list(
                "project_id", flat=True
            )
        )
        blocked.update(
            models.ProjectWorkRecord.objects.filter(subproject_id__in=ids).values_list(
                "subproject_id", flat=True
            )
        )
    blocked.update(
        models.Project.objects.filter(parent_id__in=ids)
        .exclude(status="VOIDED")
        .values_list("parent_id", flat=True)
    )
    for project in projects:
        project._void_blocked = project.pk in blocked


def permission_conversion_blockers():
    """Read-only domain differences requiring an explicit workflow resolution."""
    ids = list(
        models.ProjectRequirement.objects.filter(is_legacy=False, status="ACTIVE")
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    if not ids:
        return []
    return [
        {
            "reason": "legacy_project_creation_requires_resolution",
            "requirement_ids": ids,
            "message": (
                "非历史 ACTIVE 需求仍支持旧直接创建接口；"
                "须明确处理旧流程依赖后重新预览，转换不会修改需求状态。"
            ),
        }
    ]


def project_v1_preflight():
    result = {"schema_ready": False, "issues": []}
    with connection.cursor() as cursor:
        tables = set(connection.introspection.table_names(cursor))

        def collect(table, pk, condition, issue):
            if table not in tables:
                return
            quote = connection.ops.quote_name
            cursor.execute(
                f"SELECT {quote(pk)} FROM {quote(table)} WHERE {condition} ORDER BY {quote(pk)}"
            )
            ids = [row[0] for row in cursor.fetchall()]
            if ids:
                result["issues"].append(
                    {"table": table, "issue": issue, "count": len(ids), "ids": ids}
                )

        columns = (
            {c.name for c in connection.introspection.get_table_description(cursor, "project")}
            if "project" in tables
            else set()
        )
        result["schema_ready"] = "is_legacy" in columns
        missing_ordinary_requirement = (
            "(project_type = 'ORDINARY' AND requirement_id IS NULL"
            + (" AND project_origin <> 'HISTORICAL_IMPORT'" if "project_origin" in columns else "")
            + ")"
        )
        collect(
            "project",
            "project_id",
            (
                "is_legacy = true OR pm_id IS NULL OR "
                f"{missing_ordinary_requirement} OR "
                "(project_type = 'SUBPROJECT' AND "
                "(requirement_id IS NOT NULL OR parent_id IS NULL)) OR "
                "project_type NOT IN ('ORDINARY', 'SUBPROJECT')"
            )
            if "project_type" in columns
            else "is_legacy = true OR requirement_id IS NULL OR pm_id IS NULL"
            if result["schema_ready"]
            else "true",
            "legacy_project_backfill",
        )
        if result["schema_ready"]:
            allowed_statuses = ", ".join(f"'{status}'" for status in PROJECT_STATUS_VALUES)
            collect(
                "project",
                "project_id",
                f"is_legacy = false AND status NOT IN ({allowed_statuses})",
                "invalid_project_status",
            )
        collect(
            "project_requirement",
            "id",
            "is_legacy = true OR customer_id IS NULL" if result["schema_ready"] else "true",
            "legacy_requirement_backfill",
        )
        collect(
            "person", "person_id", "employee_no IS NULL OR employee_no = ''", "missing_employee_no"
        )
        collect(
            "customer",
            "customer_id",
            "project_prefix IS NULL OR project_prefix = ''" if result["schema_ready"] else "true",
            "missing_project_prefix",
        )
        for model in JSON_DOWNSTREAM:
            collect(model._meta.db_table, "id", "true", "unresolved_json_project_link")
        trial_columns = (
            {
                c.name
                for c in connection.introspection.get_table_description(cursor, "project_trial")
            }
            if "project_trial" in tables
            else set()
        )
        collect(
            "project_trial",
            "id",
            "project_id IS NULL" if "project_id" in trial_columns else "true",
            "unresolved_json_project_link",
        )
        for model in (models.ProjectMember, models.ProjectWorkRecord):
            collect(
                model._meta.db_table,
                model._meta.pk.column,
                "project_id IS NULL",
                "unresolved_project_link",
            )
    return result
