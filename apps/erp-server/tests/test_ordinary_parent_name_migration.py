import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

pytestmark = pytest.mark.django_db(transaction=True)


def test_cleanup_removes_only_ordinary_working_snapshot_not_historical_evidence():
    executor = MigrationExecutor(connection)
    target = ("annotation", "0065_remove_ordinary_main_project_name")
    assert target in executor.loader.graph.nodes, "Missing ordinary-field data migration"
    latest = executor.loader.graph.leaf_nodes()
    old = [
        ("annotation", "0064_pmo_initiation_permission") if node[0] == "annotation" else node
        for node in latest
    ]
    try:
        executor.migrate(old)
        apps = executor.loader.project_state(old).apps
        Application = apps.get_model("annotation", "ProjectInitiationRequest")
        Person = apps.get_model("hr", "Person")
        User = apps.get_model("iam", "User")
        Customer = apps.get_model("annotation", "Customer")
        Project = apps.get_model("annotation", "Project")
        Audit = apps.get_model("audit", "BusinessOperation")
        person = Person.objects.create(name="合成PM")
        actor = User.objects.create(username="parent-name-migration")
        customer = Customer.objects.create(customer_name="合成客户")
        parent = Project.objects.create(
            project_code="MIG-PARENT", project_name="真实主项目", customer_id=customer.pk
        )
        evidence = {"submissions": [{"snapshot": {"main_project_name": "历史提交值"}}]}
        ordinary = Application.objects.create(
            snapshot={"project_name": "普通项目", "main_project_name": "应清理"},
            details=evidence,
            version=7,
        )
        empty = Application.objects.create(snapshot={"project_name": "无冗余值"})
        child = Application.objects.create(
            project_type="SUBPROJECT",
            parent_id=parent.pk,
            parent_version=1,
            responsible_pm_id=person.pk,
            actor_id=actor.pk,
            snapshot={"project_name": "子项目", "main_project_name": "真实主项目"},
            inheritance_snapshot={"snapshot": {"main_project_name": "真实主项目"}},
            details=evidence,
        )
        audit = Audit.objects.create(
            action="application.saved",
            object_type="application",
            object_id=ordinary.pk,
            before={"main_project_name": "原值"},
            after=ordinary.snapshot,
        )
        original_time = ordinary.updated_at
        original_child = (child.snapshot, child.inheritance_snapshot, child.details)
        executor = MigrationExecutor(connection)
        executor.migrate([target])
        apps = executor.loader.project_state(latest).apps
        Application = apps.get_model("annotation", "ProjectInitiationRequest")
        ordinary = Application.objects.get(pk=ordinary.pk)
        child = Application.objects.get(pk=child.pk)
        assert ordinary.snapshot == {"project_name": "普通项目"}
        assert ordinary.version == 7 and ordinary.updated_at == original_time
        assert ordinary.details == evidence
        assert Application.objects.get(pk=empty.pk).snapshot == {"project_name": "无冗余值"}
        assert (child.snapshot, child.inheritance_snapshot, child.details) == original_child
        Audit = apps.get_model("audit", "BusinessOperation")
        assert Audit.objects.get(pk=audit.pk).before == {"main_project_name": "原值"}
        assert Audit.objects.get(pk=audit.pk).after["main_project_name"] == "应清理"
    finally:
        MigrationExecutor(connection).migrate(latest)
