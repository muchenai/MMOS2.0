from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

import pytest
from django.db import close_old_connections, connections
from ninja.errors import HttpError
from tests.test_project_trials import _approved_trial

from modules.annotation.models import ProjectStatusHistory, ProjectTrialResultRevision
from modules.annotation.services import record_trial_result
from modules.iam.models import User

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def settings_override(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


@pytest.mark.parametrize("result", ["SUCCESS", "FAILURE"])
def test_concurrent_result_registration_has_one_winner(result):
    _pmo, pm, project, trial = _approved_trial()
    actor_id = int(pm.session.get("_auth_user_id"))
    barrier = Barrier(2)

    def run():
        close_old_connections()
        try:
            actor = User.objects.get(pk=actor_id)
            barrier.wait(timeout=10)
            try:
                return record_trial_result(
                    actor,
                    trial.pk,
                    {
                        "version": trial.version,
                        "result": result,
                        "failure_reason": "failure",
                        "retrospective_content": "review",
                    },
                )
            except HttpError as exc:
                return exc.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [future.result(timeout=20) for future in (pool.submit(run), pool.submit(run))]

    assert sum(isinstance(result, dict) for result in results) == 1
    assert 409 in results
    trial.refresh_from_db()
    project.refresh_from_db()
    assert trial.status == ("SUCCEEDED" if result == "SUCCESS" else "FAILED")
    assert project.status == ("WAITING_QUOTE" if result == "SUCCESS" else "ENDED")
    assert ProjectTrialResultRevision.objects.filter(trial=trial).count() == 1
    assert ProjectStatusHistory.objects.filter(project=project).count() == (
        2 if result == "SUCCESS" else 3
    )


def test_result_registration_rolls_back_when_revision_write_fails():
    _pmo, pm, project, trial = _approved_trial()
    actor = User.objects.get(pk=int(pm.session.get("_auth_user_id")))
    initial_version = trial.version

    with (
        patch(
            "modules.annotation.use_cases.trials.ProjectTrialResultRevision.objects.create",
            side_effect=RuntimeError("revision write failed"),
        ),
        pytest.raises(RuntimeError, match="revision write failed"),
    ):
        record_trial_result(
            actor,
            trial.pk,
            {"version": trial.version, "result": "SUCCESS"},
        )

    project.refresh_from_db()
    trial.refresh_from_db()
    assert project.status == "TRIAL"
    assert trial.status == "IN_PROGRESS"
    assert trial.result == ""
    assert trial.first_result_at is None
    assert trial.version == initial_version
    assert ProjectTrialResultRevision.objects.filter(trial=trial).count() == 0
    assert ProjectStatusHistory.objects.filter(project=project).count() == 1
