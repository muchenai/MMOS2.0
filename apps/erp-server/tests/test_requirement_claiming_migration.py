import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

pytestmark = pytest.mark.django_db(transaction=True)


def test_claiming_migration_preserves_approved_projects_and_reverses():
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    old = [("annotation", "0046_projectrequirement_expires_at_and_more")]
    new = [("annotation", "0047_requirement_claiming")]
    executor.migrate(old)
    apps = executor.loader.project_state(old).apps
    Requirement = apps.get_model("annotation", "ProjectRequirement")
    Application = apps.get_model("annotation", "ProjectInitiationRequest")
    Project = apps.get_model("annotation", "Project")
    Customer = apps.get_model("annotation", "Customer")
    try:
        customer = Customer.objects.create(customer_code="MIG", customer_name="迁移客户")
        cases = []
        for status in ("EDITING", "RETURNED", "SUBMITTED", "APPROVED", "WITHDRAWN"):
            row = Requirement.objects.create(status="CLAIMED", is_legacy=False, version=7)
            Application.objects.create(
                requirement_id=row.pk, status=status, snapshot={"keep": True}
            )
            cases.append((row.pk, status in {"EDITING", "RETURNED", "SUBMITTED"}))
        orphan = Requirement.objects.create(status="CLAIMED", is_legacy=False, version=7)
        legacy = Requirement.objects.create(status="CLAIMED", is_legacy=True, version=7)
        Application.objects.create(requirement_id=legacy.pk, status="EDITING")
        linked = Requirement.objects.create(status="CLAIMED", is_legacy=False, version=7)
        Application.objects.create(requirement_id=linked.pk, status="EDITING")
        Project.objects.create(
            requirement_id=linked.pk,
            customer_id=customer.pk,
            project_code="MIG-EXISTING",
            project_name="保留现有项目",
        )
        cases += [(orphan.pk, False), (legacy.pk, False), (linked.pk, False)]
        snapshots = list(Application.objects.order_by("id").values())
        executor = MigrationExecutor(connection)
        executor.migrate(new)
        for pk, converted in cases:
            row = Requirement.objects.get(pk=pk)
            assert row.status == ("CLAIMING" if converted else "CLAIMED")
            assert row.version == (8 if converted else 7)
        assert list(Application.objects.order_by("id").values()) == snapshots
        assert Project.objects.filter(project_code="MIG-EXISTING").exists()
        MigrationExecutor(connection).migrate(old)
        assert set(Requirement.objects.values_list("status", flat=True)) == {"CLAIMED"}
        for pk, converted in cases:
            assert Requirement.objects.get(pk=pk).version == (9 if converted else 7)
    finally:
        MigrationExecutor(connection).migrate(leaves)
