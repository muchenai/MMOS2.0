"""The shared badge must preserve every independently introduced work queue."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from modules.annotation import services as annotation_services
from modules.approval.services import todo_count
from modules.approval.use_cases import todos


@pytest.mark.parametrize(
    ("approval_count", "startup_count", "operating_count", "signing_count", "expected"),
    [(2, 3, 5, 7, 17), (0, 3, 0, 0, 3), (0, 0, 5, 0, 5), (0, 0, 0, 7, 7), (0, 0, 0, 0, 0)],
)
def test_todo_count_combines_approval_startup_operating_and_signing_queues(
    monkeypatch, approval_count, startup_count, operating_count, signing_count, expected
):
    actor = SimpleNamespace(is_active=True)
    authorization = {"actor": actor, "granular": False}
    read_authorization = Mock(return_value=authorization)
    approval_rows = Mock()
    approval_rows.count.return_value = approval_count
    query = Mock(return_value=approval_rows)
    startup = Mock(return_value=startup_count)
    operating = Mock(return_value=operating_count)
    signing = Mock(return_value=signing_count)
    invoice = Mock(return_value=0)
    quotation = Mock(return_value=0)
    # The personnel schedule badge (real-user paths are tested in annotation) adds all four kinds.
    personnel = Mock(return_value={"confirm": 1, "backfill": 1, "coordination": 1, "returns": 1})
    monkeypatch.setattr(todos, "_read_authorization", read_authorization)
    monkeypatch.setattr(todos, "_todo_query", query)
    monkeypatch.setattr(annotation_services, "invoice_todo_count", invoice)
    monkeypatch.setattr(annotation_services, "pending_startup_count", startup)
    monkeypatch.setattr(annotation_services, "operating_issue_count", operating)
    monkeypatch.setattr(annotation_services, "signing_todo_count", signing)
    monkeypatch.setattr(annotation_services, "quotation_todo_count", quotation)
    monkeypatch.setattr(annotation_services, "personnel_schedule_todo_counts", personnel)

    assert todo_count(actor) == {"count": expected + 4}

    read_authorization.assert_called_once_with(actor)
    query.assert_called_once_with(actor, "PENDING", authorization)
    # Every queue reuses the one request snapshot instead of re-evaluating IAM.
    for queue in (invoice, startup, operating, signing, quotation, personnel):
        queue.assert_called_once_with(actor, authorization=authorization)
