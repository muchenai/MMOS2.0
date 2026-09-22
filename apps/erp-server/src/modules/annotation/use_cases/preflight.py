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
    # Trials have a trustworthy FK now. Only this project's trial or an
    # unresolved historical trial can block voiding; other projects are unrelated.
    if models.ProjectTrial.objects.filter(Q(project=project) | Q(project__isnull=True)).exists():
        return True
    # Historical JSON has no trustworthy FK/schema: never infer association from a name or
    # unchecked JSON ID. Any such row requires an explicit backfill before void is enabled.
    if any(model.objects.exists() for model in JSON_DOWNSTREAM):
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
        collect(
            "project",
            "project_id",
            "is_legacy = true OR requirement_id IS NULL OR pm_id IS NULL"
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
        trial_table = models.ProjectTrial._meta.db_table
        if trial_table in tables:
            trial_columns = {
                column.name
                for column in connection.introspection.get_table_description(cursor, trial_table)
            }
            collect(
                trial_table,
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
