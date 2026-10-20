"""Deterministic broker clock delivers real Celery task entrypoints and ETA jobs."""

from datetime import timedelta

import pytest
from django.utils import timezone

from granular_helpers import grant_operation
from modules.audit.models import BusinessOperation
from modules.integration import services, tasks
from modules.integration.models import FeishuPersonMapping, PersonIdentityLinkBatch
from test_person_link_preview import case as preview_case  # noqa: F401
from test_person_link_preview import upstream as preview_upstream  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def case(request):
    return request.getfixturevalue("preview_case")


@pytest.fixture
def upstream(request):
    return request.getfixturevalue("preview_upstream")


class WorkerLost(BaseException):
    pass


@pytest.fixture
def broker(monkeypatch, django_capture_on_commit_callbacks):
    class Broker:
        now = timezone.now()
        jobs = []
        deliveries = 0
        failures = 0
        publications = 0

        def publish(self, task, args, countdown=0, **kwargs):
            self.publications += 1
            if self.failures:
                self.failures -= 1
                raise ConnectionError("synthetic broker unavailable")
            self.jobs.append((self.now + timedelta(seconds=countdown), task, args))

        def drain(self):
            while self.jobs:
                assert self.deliveries < 30, "unbounded recovery publication"
                self.jobs.sort(key=lambda job: job[0])
                due, task, args = self.jobs.pop(0)
                self.now = max(self.now, due)
                self.deliveries += 1
                try:
                    with django_capture_on_commit_callbacks(execute=True):
                        task.run(*args)
                except WorkerLost:
                    # Broker redelivers the unacknowledged job once, before lease expiry.
                    self.jobs.append((self.now, task, args))

    queue = Broker()
    monkeypatch.setattr(timezone, "now", lambda: queue.now)
    for task in (
        tasks.read_person_link_preview_task,
        tasks.execute_person_link_batch_task,
        tasks.refresh_person_link_approvals_task,
    ):
        monkeypatch.setattr(
            task,
            "apply_async",
            lambda args=None, _task=task, **kw: queue.publish(_task, args, **kw),
        )
    return queue


@pytest.mark.parametrize("phase", ["preview", "execution"])
@pytest.mark.parametrize("repeated_loss", [False, True])
def test_worker_loss_and_early_redelivery_recover_using_queued_eta_only(
    case, upstream, broker, django_capture_on_commit_callbacks, phase, repeated_loss
):
    for code in ("integration.manage_mapping", "hr.edit_person"):
        grant_operation(case.owner, code)
    with django_capture_on_commit_callbacks(execute=True):
        batch = services.create_person_link_preview(
            case.actor, person_ids=[case.person.pk], profiles=["login"], idempotency_key="loss"
        )
    if phase == "execution":
        broker.drain()
        current = PersonIdentityLinkBatch.objects.get(pk=batch["id"])
        with django_capture_on_commit_callbacks(execute=True):
            services.confirm_person_link_preview(
                case.actor,
                current.pk,
                version=current.version,
                item_ids=[current.items.get().pk],
                idempotency_key="loss-confirm",
            )
    losses = []

    def crash():
        losses.append(broker.now)
        if repeated_loss:
            upstream.during = crash
        raise WorkerLost()

    upstream.during = crash
    broker.drain()
    current = PersonIdentityLinkBatch.objects.get(pk=batch["id"])
    assert current.status == (
        "FAILED" if repeated_loss else "READY" if phase == "preview" else "SUCCEEDED"
    )
    assert len(losses) == (4 if repeated_loss else 1)
    assert (current.attempt if phase == "preview" else current.items.get().attempt) == (
        4 if repeated_loss else 2
    )
    assert FeishuPersonMapping.objects.count() == (phase == "execution" and not repeated_loss)
    assert BusinessOperation.objects.filter(action="feishu_mapping.saved").count() == (
        phase == "execution" and not repeated_loss
    )
    if repeated_loss:
        assert current.items.get().error_code == "READ_RETRIES_EXHAUSTED"


def test_preview_late_ack_policy_allows_lost_worker_redelivery():
    assert tasks.read_person_link_preview_task.acks_late
    assert tasks.read_person_link_preview_task.reject_on_worker_lost


def test_execution_enqueue_failure_terminalizes_with_safe_repreview(
    case, upstream, broker, django_capture_on_commit_callbacks
):
    for code in ("integration.manage_mapping", "hr.edit_person"):
        grant_operation(case.owner, code)
    value = services.create_person_link_preview(
        case.actor, person_ids=[case.person.pk], profiles=["login"], idempotency_key="queue-fail"
    )
    services.read_person_link_preview(value["id"])
    batch = PersonIdentityLinkBatch.objects.get(pk=value["id"])
    broker.failures = 1
    with django_capture_on_commit_callbacks(execute=True):
        services.confirm_person_link_preview(
            case.actor,
            batch.pk,
            version=batch.version,
            item_ids=[batch.items.get().pk],
            idempotency_key="confirm-fail",
        )
    broker.drain()
    batch.refresh_from_db()
    assert batch.status == "FAILED"
    assert batch.items.get().error_code == "ENQUEUE_FAILED"
    assert not FeishuPersonMapping.objects.exists()


@pytest.mark.parametrize("phase", ["preview", "execution"])
def test_watchdog_publication_failure_is_observable_without_false_acceptance_marker(
    case, upstream, broker, django_capture_on_commit_callbacks, phase
):
    for code in ("integration.manage_mapping", "hr.edit_person"):
        grant_operation(case.owner, code)
    with django_capture_on_commit_callbacks(execute=True):
        value = services.create_person_link_preview(
            case.actor,
            person_ids=[case.person.pk],
            profiles=["login"],
            idempotency_key="watchdog-outage",
        )
    if phase == "execution":
        broker.drain()
        batch = PersonIdentityLinkBatch.objects.get(pk=value["id"])
        with django_capture_on_commit_callbacks(execute=True):
            services.confirm_person_link_preview(
                case.actor,
                batch.pk,
                version=batch.version,
                item_ids=[batch.items.get().pk],
                idempotency_key="watchdog-confirm",
            )

    def crash():
        broker.failures = 1  # The on-commit watchdog publication is the failing boundary.
        raise WorkerLost()

    upstream.during = crash
    broker.drain()
    batch = PersonIdentityLinkBatch.objects.get(pk=value["id"])
    assert batch.status == "FAILED"
    item = batch.items.get()
    assert item.error_code == "ENQUEUE_FAILED"
    assert (item if phase == "execution" else batch).recovery_token is None
    assert not FeishuPersonMapping.objects.exists()


@pytest.mark.parametrize("phase", ["preview", "execution"])
def test_duplicate_eta_delivery_never_reexecutes_completed_work(
    case, upstream, broker, django_capture_on_commit_callbacks, phase
):
    for code in ("integration.manage_mapping", "hr.edit_person"):
        grant_operation(case.owner, code)
    with django_capture_on_commit_callbacks(execute=True):
        value = services.create_person_link_preview(
            case.actor,
            person_ids=[case.person.pk],
            profiles=["login"],
            idempotency_key="duplicate-eta",
        )
    if phase == "execution":
        broker.drain()
        batch = PersonIdentityLinkBatch.objects.get(pk=value["id"])
        with django_capture_on_commit_callbacks(execute=True):
            services.confirm_person_link_preview(
                case.actor,
                batch.pk,
                version=batch.version,
                item_ids=[batch.items.get().pk],
                idempotency_key="duplicate-confirm",
            )
    original = broker.publish

    def duplicate(task, args, countdown=0, **kwargs):
        original(task, args, countdown, **kwargs)
        if countdown:
            original(task, args, countdown + 1, **kwargs)

    broker.publish = duplicate
    broker.drain()
    batch = PersonIdentityLinkBatch.objects.get(pk=value["id"])
    assert batch.status == ("READY" if phase == "preview" else "SUCCEEDED")
    assert (batch.attempt if phase == "preview" else batch.items.get().attempt) == 1
    assert BusinessOperation.objects.filter(action="feishu_mapping.saved").count() == (
        phase == "execution"
    )
