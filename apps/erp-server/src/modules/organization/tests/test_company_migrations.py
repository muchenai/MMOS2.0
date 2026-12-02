"""扩展阶段的公司字段在当前迁移图中保持可空且带索引。"""

from django.db.migrations.loader import MigrationLoader


def test_expansion_graph_contains_nullable_company_fields():
    loader = MigrationLoader(None)
    assert ("organization", "0004_company_position_expand") in loader.graph.nodes
    assert ("hr", "0013_assignment_company_expand") in loader.graph.nodes
    state = loader.project_state().apps
    for app, name in [
        ("organization", "Organization"),
        ("organization", "Position"),
        ("hr", "Person"),
        ("hr", "EmploymentAssignment"),
    ]:
        field = state.get_model(app, name)._meta.get_field("company")
        assert field.null and field.db_index
