import pytest

from modules.integration import services
from modules.integration.feishu.table_client import FeishuTableClient


@pytest.mark.parametrize("wiki", [False, True])
def test_sheet_order_does_not_resolve_an_unselected_workbook(monkeypatch, wiki):
    def get(self, path, params=None):
        if "get_node" in path:
            return {"node": {"obj_type": "sheet", "obj_token": "book"}}
        return {"sheets": [{"sheet_id": "s2", "index": 1}, {"sheet_id": "s1", "index": 0}]}

    monkeypatch.setattr(FeishuTableClient, "get", get)
    url = "https://tenant.feishu.cn/" + ("wiki/node" if wiki else "sheets/book")
    with pytest.raises(services.ProjectTableSourceError, match="source_selection_required"):
        services.resolve_project_table_source(url)
    assert services.project_table_source_options(url)[0]["table_id"] == "s1"
    assert services.resolve_project_table_source(url + "?sheet=s2").table_id == "s2"
    with pytest.raises(ValueError, match="sheet_not_found"):
        services.resolve_project_table_source(url + "?sheet=missing")

    assert services.resolve_project_output_source(url + "?sheet=s2").table_id == "s2"


@pytest.mark.parametrize(
    "query,table,view", [("", "t2", "v2"), ("?table=t1", "t1", "v1"), ("?view=v1", "t1", "v1")]
)
def test_default_base_and_partial_parameters(monkeypatch, query, table, view):
    def pages(self, path, params=None):
        if path.endswith("/tables"):
            return [{"table_id": "t2"}, {"table_id": "t1"}]
        return [{"view_id": "v2" if "/t2/" in path else "v1"}]

    monkeypatch.setattr(FeishuTableClient, "pages", pages)
    result = services.resolve_project_table_source("https://tenant.feishu.cn/base/book" + query)
    assert (result.table_id, result.view_id) == (table, view)


def test_empty_first_table_does_not_silently_switch(monkeypatch):
    def pages(self, path, params=None):
        if path.endswith("/tables"):
            return [{"table_id": "t1"}, {"table_id": "t2"}]
        return [] if "/t1/" in path else [{"view_id": "v2"}]

    monkeypatch.setattr(FeishuTableClient, "pages", pages)
    with pytest.raises(ValueError, match="view_not_found"):
        services.resolve_project_table_source("https://tenant.feishu.cn/base/book")
