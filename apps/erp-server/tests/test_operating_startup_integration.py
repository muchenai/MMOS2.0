"""The shared badge must preserve both independently introduced work queues."""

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
    actor = object()
    authorization = {"actor": actor}
    read_authorization = Mock(return_value=authorization)
    approval_rows = Mock()
    approval_rows.count.return_value = approval_count
    query = Mock(return_value=approval_rows)
    startup = Mock(return_value=startup_count)
    operating = Mock(return_value=operating_count)
    signing = Mock(return_value=signing_count)
    monkeypatch.setattr(todos, "_read_authorization", read_authorization)
    monkeypatch.setattr(todos, "_todo_query", query)
    monkeypatch.setattr(annotation_services, "pending_startup_count", startup)
    monkeypatch.setattr(annotation_services, "operating_issue_count", operating)
    monkeypatch.setattr(annotation_services, "signing_todo_count", signing)

    assert todo_count(actor) == {"count": expected}

    read_authorization.assert_called_once_with(actor)
    query.assert_called_once_with(actor, "PENDING", authorization)
    startup.assert_called_once_with(actor)
    operating.assert_called_once_with(actor)
    signing.assert_called_once_with(actor)
