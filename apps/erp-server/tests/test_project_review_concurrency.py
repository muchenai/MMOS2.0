from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import close_old_connections, connections
from ninja.errors import HttpError
from tests.test_project_review import _submitted_application

from modules.annotation.models import Project, ProjectInitiationRequest, ProjectTrial
from modules.annotation.services import (
    force_withdraw_application,
    review_application,
    withdraw_application,
)
from modules.approval.models import ApprovalAction
from modules.iam.models import User

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def settings_override(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def test_review_and_withdraw_compete_for_one_terminal_result():
    pmo, pm, application_id, submitted = _submitted_application()
    pmo_id = int(pmo.session.get("_auth_user_id"))
    pm_id = int(pm.session.get("_auth_user_id"))
    barrier = Barrier(2)

    def run(actor_id, operation):
        close_old_connections()
        try:
            actor = User.objects.get(pk=actor_id)
            barrier.wait(timeout=10)
            try:
                return operation(actor)
            except HttpError as exc:
                return exc.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        review = pool.submit(
            run,
            pmo_id,
            lambda actor: review_application(
                actor,
                application_id,
                {"version": submitted["version"], "decision": "APPROVE"},
            ),
        )
        withdraw = pool.submit(
            run,
            pm_id,
            lambda actor: withdraw_application(
                actor,
                application_id,
                {"version": submitted["version"], "reason": "并发撤回"},
            ),
        )
        results = [review.result(timeout=20), withdraw.result(timeout=20)]

    assert sum(isinstance(result, dict) for result in results) == 1
    assert 409 in results
    application = ProjectInitiationRequest.objects.get(pk=application_id)
    if application.status == "APPROVED":
        assert Project.objects.count() == 1
        assert ProjectTrial.objects.count() == 1
        assert ApprovalAction.objects.count() == 1
    else:
        assert application.status == "WITHDRAWN"
        assert Project.objects.count() == 0
        assert ProjectTrial.objects.count() == 0
        assert ApprovalAction.objects.count() == 0


def test_force_withdraw_opens_its_own_transaction():
    pmo, _pm, application_id, submitted = _submitted_application()
    actor = User.objects.get(pk=int(pmo.session.get("_auth_user_id")))

    result = force_withdraw_application(
        actor,
        application_id,
        {"version": submitted["version"], "reason": "PMO终止申请"},
    )

    assert result["status"] == "WITHDRAWN"
    assert ProjectInitiationRequest.objects.get(pk=application_id).status == "WITHDRAWN"
