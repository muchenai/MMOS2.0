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
