"""已应用的客户序列历史迁移仍在迁移图中，且不产生冲突叶子。"""

from django.db.migrations.loader import MigrationLoader

LEGACY = ("annotation", "0026_customer_number_sequence")


def test_recorded_customer_sequence_history_is_recognized_without_conflicting_leaves():
    loader = MigrationLoader(None)
    assert LEGACY in loader.graph.nodes, "已应用的旧序列迁移必须恢复到代码迁移图"
    assert not loader.detect_conflicts()
    sequence = loader.project_state().apps.get_model("annotation", "CustomerNumberSequence")
    assert sequence._meta.db_table == "annotation_customer_identifier_sequence"
    assert {field.name for field in sequence._meta.fields} == {
        "key",
        "customer_code_value",
        "project_prefix_value",
    }
