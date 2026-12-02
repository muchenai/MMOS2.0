"""模型归属搬迁迁移只调整状态，不对业务表执行 DDL。"""

from django.db.migrations.executor import MigrationExecutor

FINAL = ("annotation", "0007_transfer_model_ownership")


def test_moving_models_produces_no_business_table_ddl():
    executor = MigrationExecutor(None)
    assert FINAL in executor.loader.graph.nodes, "缺少保留数据的归属迁移"
    from django.db.migrations import RunPython, SeparateDatabaseAndState

    selected = [
        key for key in executor.loader.graph.nodes if key == FINAL or "move_owned" in key[1]
    ]
    assert len(selected) == 7
    for key in selected:
        for operation in executor.loader.graph.nodes[key].operations:
            if isinstance(operation, SeparateDatabaseAndState):
                assert operation.database_operations == []
            else:
                assert key == FINAL and isinstance(operation, RunPython)
                assert operation.reverse_code is not None
