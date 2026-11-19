import pytest

from modules.integration import services
from modules.integration.feishu.table_client import FeishuTableClient


@pytest.mark.parametrize("wiki", [False, True])
def test_workbook_options_return_all_sheets_without_selecting_first(monkeypatch, wiki):
    def get(self, path, params=None):
        if path == "wiki/v2/spaces/get_node":
            return {"node": {"obj_type": "sheet", "obj_token": "book1"}}
        return {
            "sheets": [{"sheet_id": "s2", "title": "质检"}, {"sheet_id": "s1", "title": "标注"}]
        }

    monkeypatch.setattr(FeishuTableClient, "get", get)
    path = "wiki/node1" if wiki else "sheets/book1"
    options = services.project_table_source_options(f"https://tenant.feishu.cn/{path}")
    assert options == [
        dict(
            label="质检",
            canonical_url="https://tenant.feishu.cn/sheets/book1?sheet=s2",
            resource_kind="SHEETS",
            document_id="book1",
            table_id="s2",
            view_id="",
        ),
        dict(
            label="标注",
            canonical_url="https://tenant.feishu.cn/sheets/book1?sheet=s1",
            resource_kind="SHEETS",
            document_id="book1",
            table_id="s1",
            view_id="",
        ),
    ]


def test_base_options_preserve_explicit_table_and_view_selection(monkeypatch):
    def pages(self, path, params=None):
        if path.endswith("/tables"):
            return [{"table_id": "t1", "name": "产出"}]
        return [{"view_id": "v1", "view_name": "标注"}, {"view_id": "v2", "view_name": "质检"}]

    monkeypatch.setattr(FeishuTableClient, "pages", pages)
    options = services.project_table_source_options("https://tenant.feishu.cn/base/book1?view=v2")
    assert [item["canonical_url"] for item in options] == [
        "https://tenant.feishu.cn/base/book1?table=t1&view=v2"
    ]
    assert options[0]["label"] == "产出 / 质检"


def test_base_view_without_a_unique_parent_offers_each_matching_table(monkeypatch):
    def pages(self, path, params=None):
        if path.endswith("/tables"):
            return [{"table_id": "t1"}, {"table_id": "t2"}]
        return [{"view_id": "v"}]

    monkeypatch.setattr(FeishuTableClient, "pages", pages)
    url = "https://tenant.feishu.cn/base/book?view=v"
    choices = services.project_table_source_options(url)
    assert [choice["canonical_url"] for choice in choices] == [
        "https://tenant.feishu.cn/base/book?table=t1&view=v",
        "https://tenant.feishu.cn/base/book?table=t2&view=v",
    ]
    with pytest.raises(services.ProjectTableSourceError, match="source_selection_required"):
        services.resolve_project_output_source(url)
    assert services.resolve_project_output_source(choices[1]["canonical_url"]).table_id == "t2"


@pytest.mark.parametrize("path", ["sheets/book?view=v", "base/book?sheet=s"])
def test_explicit_identifier_cannot_bind_an_unrelated_resource_kind(monkeypatch, path):
    monkeypatch.setattr(FeishuTableClient, "get", lambda *a, **kw: {"sheets": [{"sheet_id": "s"}]})
    monkeypatch.setattr(
        FeishuTableClient,
        "pages",
        lambda self, path: [{"table_id": "t"}] if path.endswith("/tables") else [{"view_id": "v"}],
    )
    with pytest.raises(services.ProjectTableSourceError, match="invalid_source_url"):
        services.resolve_project_output_source(f"https://tenant.feishu.cn/{path}")


@pytest.mark.parametrize("wiki", [False, True])
def test_unique_base_view_is_available_even_after_empty_tables(monkeypatch, wiki):
    monkeypatch.setattr(
        FeishuTableClient,
        "get",
        lambda *a, **kw: {"node": {"obj_type": "bitable", "obj_token": "book"}},
    )

    def pages(self, path, params=None):
        if path.endswith("/tables"):
            return [{"table_id": "empty"}, {"table_id": "t2"}]
        return [] if "/empty/" in path else [{"view_id": "v2"}]

    monkeypatch.setattr(FeishuTableClient, "pages", pages)
    path = "wiki/node" if wiki else "base/book"
    options = services.project_table_source_options(f"https://tenant.feishu.cn/{path}")
    assert [item["canonical_url"] for item in options] == [
        "https://tenant.feishu.cn/base/book?table=t2&view=v2"
    ]
    locator = services.resolve_project_output_source(f"https://tenant.feishu.cn/{path}")
    assert (locator.kind, locator.document_id, locator.table_id, locator.view_id) == (
        "BASE",
        "book",
        "t2",
        "v2",
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/sheets/book",
        "https://tenant.feishu.cn/docx/book",
        "https://tenant.feishu.cn/sheets/book?sheet=%2Fbad",
        "https://tenant.feishu.cn/sheets/book?sheet=s1&sheet=s2",
        "https://tenant.feishu.cn:bad/sheets/book",
        "https://tenant.feishu.cn/sheets/book#sheet=s1",
    ],
)
def test_options_reject_malformed_sources_before_network(monkeypatch, url):
    def unexpected(*args, **kwargs):
        pytest.fail("invalid URL must be rejected before external reads")

    monkeypatch.setattr(FeishuTableClient, "get", unexpected)
    with pytest.raises(services.ProjectTableSourceError):
        services.project_table_source_options(url)
