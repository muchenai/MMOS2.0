from datetime import UTC, datetime

from modules.annotation.schemas import OperationEntry


def test_system_operation_history_accepts_missing_actor():
    row = OperationEntry(
        id=1,
        actor_id=None,
        actor_name="系统",
        action="system",
        before={},
        after={},
        reason="",
        created_at=datetime.now(UTC),
    )
    assert row.actor_id is None
