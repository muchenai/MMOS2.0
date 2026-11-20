from datetime import date


def test_output_readiness_distinguishes_unconfigured_and_synced_sources(
    output_fixture, monkeypatch
):
    from modules.annotation.models import ProjectOutputSyncJob
    from modules.annotation.use_cases.operations import project_costs

    f = output_fixture
    monkeypatch.setattr(project_costs, "output_authorization", lambda actor: {})
    monkeypatch.setattr(project_costs, "output_allowed", lambda *args, **kwargs: True)
    monkeypatch.setattr(project_costs, "output_sync_allowed", lambda *args, **kwargs: True)

    assert project_costs._output_readiness(f.actor, f.project) == {
        "source_status": "UNCONFIGURED",
        "sync_status": "NOT_SYNCED",
        "latest_job_id": None,
        "latest_sync_at": None,
        "can_manage": True,
        "can_sync": True,
    }

    config = f.configure()
    configured = project_costs._output_readiness(f.actor, f.project)
    assert configured["source_status"] == "CONFIGURED"
    assert configured["sync_status"] == "NOT_SYNCED"
    assert configured["latest_job_id"] is None

    job = ProjectOutputSyncJob.objects.create(
        project=f.project,
        actor=f.actor,
        status="SUCCEEDED",
        date_from=date(2026, 10, 1),
        date_to=date(2026, 10, 14),
        source_version=config["version"],
        logical_source_id=config["logical_source_id"],
    )
    synced = project_costs._output_readiness(f.actor, f.project)
    assert synced["sync_status"] == "SUCCEEDED"
    assert synced["latest_job_id"] == job.pk
    assert synced["latest_sync_at"] == job.requested_at
