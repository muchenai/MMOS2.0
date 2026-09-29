import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

pytestmark = pytest.mark.django_db(transaction=True)


def test_project_risk_backfill_uses_only_linked_approved_application_snapshot():
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    old = [("annotation", "0032_trial_outcome_and_retrospective_flow")]
    try:
        executor.migrate(old)
        old_apps = executor.loader.project_state(old).apps
        Customer = old_apps.get_model("annotation", "Customer")
        Project = old_apps.get_model("annotation", "Project")
        Application = old_apps.get_model("annotation", "ProjectInitiationRequest")
        customer = Customer.objects.create(customer_code="RISK", customer_name="风险客户")
        approved_project = Project.objects.create(
            project_code="RISK-1", project_name="已审核项目", customer_id=customer.pk
        )
        unapproved_project = Project.objects.create(
            project_code="RISK-2", project_name="未审核项目", customer_id=customer.pk
        )
        missing_project = Project.objects.create(
            project_code="RISK-3", project_name="无申请项目", customer_id=customer.pk
        )
        Application.objects.create(
            project_id=approved_project.pk, status="APPROVED", snapshot={"risk_level": "高"}
        )
        Application.objects.create(
            project_id=unapproved_project.pk, status="RETURNED", snapshot={"risk_level": "低"}
        )

        executor = MigrationExecutor(connection)
        executor.migrate([("annotation", "0033_project_risk_level")])
        new_apps = executor.loader.project_state([("annotation", "0033_project_risk_level")]).apps
        NewProject = new_apps.get_model("annotation", "Project")
        assert NewProject.objects.get(pk=approved_project.pk).risk_level == "高"
        assert NewProject.objects.get(pk=unapproved_project.pk).risk_level is None
        assert NewProject.objects.get(pk=missing_project.pk).risk_level is None
    finally:
        MigrationExecutor(connection).migrate(latest)
