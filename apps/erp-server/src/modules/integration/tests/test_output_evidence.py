import pytest

from modules.integration import services
from modules.integration.feishu.table_client import FeishuTableClient


def test_explicit_absent_ids_only_for_base_deletion(monkeypatch):
    def read(self, document, table, ids):
        assert (document, table, tuple(ids)) == (
            "app1",
            "table1",
            ("present", "absent", "forbidden"),
        )
        return {
            "records": [{"record_id": "present", "fields": {}}],
            "absent_record_ids": ["absent"],
            "forbidden_record_ids": ["forbidden"],
        }

    monkeypatch.setattr(FeishuTableClient, "batch_get_records", read)
    result = services.verify_project_table_records(
        services.ProjectTableLocator("BASE", "app1", "table1", "view1"),
        ["present", "absent", "forbidden"],
    )
    assert result.absent_record_ids == ("absent",)
    assert result.unresolved_record_ids == ("forbidden",)


def test_incomplete_record_evidence_never_confirms_absence(monkeypatch):
    monkeypatch.setattr(
        FeishuTableClient,
        "batch_get_records",
        lambda *a: {"records": [], "absent_record_ids": [], "forbidden_record_ids": []},
    )
    with pytest.raises(services.ProjectTableSourceError, match="incomplete_record_evidence"):
        services.verify_project_table_records(
            services.ProjectTableLocator("BASE", "app1", "table1", "view1"), ["r1"]
        )


@pytest.mark.parametrize("wrong_range", [False, True])
def test_sheet_evidence_requires_same_revision_and_exact_subtable(monkeypatch, wrong_range):
    def read(self, path, params=None):
        if path.endswith("/sheets/query"):
            return {
                "sheets": [
                    {"sheet_id": "sheet1", "grid_properties": {"row_count": 2, "column_count": 2}}
                ]
            }
        tail = "%21A1%3AB1" in path
        return {
            "valueRange": {
                "range": "other!A1:B2"
                if wrong_range
                else "sheet1!A1:B1"
                if tail
                else "sheet1!A1:B2",
                "revision": 3,
                "values": [["工号", "日期"]] if tail else [["工号", "日期"], ["001", "2026-10-10"]],
            }
        }

    monkeypatch.setattr(FeishuTableClient, "get", read)
    result = services.read_project_table_source(
        services.ProjectTableLocator("SHEETS", "app1", "sheet1")
    )
    assert result.deletion_verified is False if wrong_range else result.deletion_verified is True


def test_sheet_missing_revision_allows_ingestion_but_never_deletion(monkeypatch):
    def read(self, path, params=None):
        if path.endswith("/sheets/query"):
            return {
                "sheets": [
                    {"sheet_id": "sheet1", "grid_properties": {"row_count": 2, "column_count": 2}}
                ]
            }
        values = [["工号", "日期"], ["001", "2026-10-10"]]
        return {"valueRange": {"values": values[:1] if "%21A1%3AB1" in path else values}}

    monkeypatch.setattr(FeishuTableClient, "get", read)
    result = services.read_project_table_source(
        services.ProjectTableLocator("SHEETS", "app1", "sheet1")
    )
    assert result.complete and not result.deletion_verified
