"""Formula compatibility reads the selected sheet, without deletion authority."""

import copy
import json

import pytest

from modules.integration import services
from modules.integration.feishu.table_client import FeishuTableClient
from modules.integration.tests.test_project_table_formulas import install_sheet

HEADERS = ["工号", "日期", "项目名称"]
DATA = [HEADERS, ["0001", "2026/10/28", "合成项目"], ["0002", "2026/10/29", "合成项目"]]


def fixture(monkeypatch, settings, *, values=None, mutate=None, formula_row=1):
    settings.FEISHU_CALCULATED_SHEET_READ_ENABLED = True
    values = values or DATA
    formulas = copy.deepcopy(values)
    formulas[formula_row - 1] = ['=IMPORTRANGE("never-follow-this-url", "Sheet!A:C")']
    install_sheet(monkeypatch, values, formulas=formulas)
    calls = []

    def calculated(self, document_id, table_id, start, stop, columns):
        assert document_id == "doc" and table_id == "sheet1"
        calls.append((start, stop))
        span = f"A{start}:C{stop}"
        output = {
            "revision": 3,
            "has_more": False,
            "ranges": [
                {
                    "range": span,
                    "actual_range": span,
                    "row_indices": list(range(start, stop + 1)),
                    "col_indices": ["A", "B", "C"],
                    "cells": [
                        [{"value": row[i]} if i < len(row) else {} for i in range(3)]
                        for row in values[start - 1 : stop]
                    ],
                    "truncated": False,
                }
            ],
        }
        if mutate:
            mutate(output, len(calls))
        return {"output": json.dumps(output)}

    monkeypatch.setattr(FeishuTableClient, "read_calculated_cells", calculated, raising=False)
    return calls


def read(**kwargs):
    return services.read_project_table_source(
        services.ProjectTableLocator("SHEETS", "doc", "sheet1"), **kwargs
    )


def test_direct_results_preserve_selected_sheet_values_and_never_authorize_deletion(
    monkeypatch, settings
):
    calls = fixture(monkeypatch, settings)
    result = read()
    assert result.headers == tuple(HEADERS)
    assert result.rows[1].values["工号"] == "0002"
    assert result.complete and not result.errors
    assert not result.deletion_verified and not result.original_table_verified
    assert result.read_mode == "CALCULATED"
    assert result.revision == "3" and len(result.content_digest) == 64
    assert calls.count((1, 3)) == 2


def test_schema_preview_uses_same_reader_without_claiming_full_table_check(monkeypatch, settings):
    calls = fixture(monkeypatch, settings)
    result = read(schema_only=True)
    assert result.headers == tuple(HEADERS)
    assert result.rows == ()
    assert result.scope == "SCHEMA" and result.read_mode == "CALCULATED"
    assert not result.deletion_verified
    assert set(calls) == {(1, 1)}


def test_disabled_compatibility_never_calls_experimental_endpoint(monkeypatch, settings):
    calls = fixture(monkeypatch, settings)
    settings.FEISHU_CALCULATED_SHEET_READ_ENABLED = False
    with pytest.raises(services.ProjectTableSourceError, match="unsupported_source_formula"):
        read()
    assert not calls


def test_regular_sheet_keeps_existing_reader_even_when_enabled(monkeypatch, settings):
    calls = fixture(monkeypatch, settings)
    install_sheet(monkeypatch, DATA)
    result = read()
    assert result.deletion_verified and not calls
    assert result.read_mode == "STANDARD"


def test_late_formula_restarts_entire_read_and_handles_empty_tail(monkeypatch, settings):
    values = [HEADERS] + [[]] * 999 + [["0009", "2026/10/29", "合成项目"], []]
    calls = fixture(monkeypatch, settings, values=values, formula_row=1001)
    result = read()
    assert len(result.rows) == 1 and result.rows[0].values["工号"] == "0009"
    assert (1, 1000) in calls and (1001, 1002) in calls
    assert not result.deletion_verified


@pytest.mark.parametrize(
    "fault",
    [
        "has_more",
        "truncated",
        "range",
        "rows",
        "columns",
        "cells",
        "revision",
        "revision_bool",
        "revision_changes",
        "same_revision_content_changes",
        "error_header",
        "formula_value",
        "object_value",
        "empty_header",
    ],
)
def test_incomplete_unstable_or_unexpanded_results_fail_closed(monkeypatch, settings, fault):
    def mutate(output, attempt):
        block = output["ranges"][0]
        if fault == "has_more":
            output["has_more"] = True
        elif fault == "truncated":
            block["truncated"] = True
        elif fault == "range":
            block["actual_range"] = "A1:B2"
        elif fault == "rows":
            block["row_indices"] = [1, 3, 2]
        elif fault == "columns":
            block["col_indices"] = ["A", "C", "B"]
        elif fault == "cells":
            block["cells"].pop()
        elif fault == "revision":
            output.pop("revision")
        elif fault == "revision_bool":
            output["revision"] = True
        elif fault == "revision_changes":
            output["revision"] = attempt
        elif fault == "same_revision_content_changes" and attempt > 1:
            block["cells"][1][0]["value"] = "changed"
        elif fault == "error_header":
            block["cells"][0][0]["value"] = "#REF!"
        elif fault == "formula_value":
            block["cells"][1][0]["value"] = '=IMPORTRANGE("other", "A:C")'
        elif fault == "object_value":
            block["cells"][1][0]["value"] = {"unexpected": "shape"}
        elif fault == "empty_header":
            block["cells"][0] = [{}, {}, {}]

    fixture(monkeypatch, settings, mutate=mutate)
    with pytest.raises(services.ProjectTableSourceError):
        read()


def test_attendance_profile_is_not_silently_opted_into_output_compatibility(monkeypatch, settings):
    calls = fixture(monkeypatch, settings)
    with pytest.raises(services.ProjectTableSourceError, match="unsupported_source_formula"):
        read(header_profile="ATTENDANCE")
    assert not calls


def test_transport_uses_project_app_and_only_fixed_read_tool(settings):
    import httpx

    settings.FEISHU_PROJECT_APP_ID = "project-test"
    settings.FEISHU_PROJECT_APP_SECRET = "synthetic-project-secret"
    settings.FEISHU_CLIENT_ID = "login-must-not-be-used"
    seen = []

    def handler(request):
        seen.append(request)
        body = json.loads(request.content)
        if request.url.path.endswith("/auth/v3/tenant_access_token/internal"):
            assert body == {"app_id": "project-test", "app_secret": "synthetic-project-secret"}
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic-token"})
        assert request.method == "POST"
        assert (
            str(request.url)
            == "https://open.feishu.cn/open-apis/sheet_ai/v2/spreadsheets/doc/tools/invoke_read"
        )
        assert request.headers["Authorization"] == "Bearer synthetic-token"
        assert body["tool_name"] == "get_cell_ranges"
        assert json.loads(body["input"]) == {
            "excel_id": "doc",
            "sheet_id": "selected",
            "ranges": ["A1:AD10"],
            "include_styles": False,
            "skip_hidden": False,
            "cell_limit": 300,
            "max_chars": 1_000_000,
        }
        return httpx.Response(200, json={"code": 0, "data": {"output": "{}"}})

    client = FeishuTableClient(httpx.MockTransport(handler))
    assert client.read_calculated_cells("doc", "selected", 1, 10, 30) == {"output": "{}"}
    assert len(seen) == 2


def test_missing_formula_cache_is_not_treated_as_blank(monkeypatch, settings):
    def mutate(output, attempt):
        output["ranges"][0]["cells"][1][0] = {"formula": "=A2"}

    fixture(monkeypatch, settings, mutate=mutate)
    with pytest.raises(services.ProjectTableSourceError, match="source_formula_not_expanded"):
        read()


def test_unknown_cell_shape_cannot_silently_clear_values(monkeypatch, settings):
    def mutate(output, attempt):
        output["ranges"][0]["cells"][1][0] = {"text": "0001"}

    fixture(monkeypatch, settings, mutate=mutate)
    with pytest.raises(services.ProjectTableSourceError, match="calculated_source_incomplete"):
        read()


def test_computed_error_values_remain_visible_to_business_field_validation(monkeypatch, settings):
    def mutate(output, attempt):
        output["ranges"][0]["cells"][1][0]["value"] = "#N/A"

    fixture(monkeypatch, settings, mutate=mutate)
    snapshot = read()
    assert snapshot.rows[0].values["工号"] == "#N/A"
    assert not snapshot.deletion_verified


def test_failed_calculated_read_preserves_attempted_mode(monkeypatch, settings):
    fixture(monkeypatch, settings, mutate=lambda output, attempt: output.update(has_more=True))
    with pytest.raises(services.ProjectTableSourceError) as caught:
        read()
    assert caught.value.read_mode == "CALCULATED"


def test_metadata_change_rejects_results(monkeypatch, settings):
    fixture(monkeypatch, settings)
    original = FeishuTableClient.get
    reads = 0

    def get(self, path, params=None):
        nonlocal reads
        result = original(self, path, params)
        if path.endswith("/sheets/query"):
            reads += 1
            if reads > 1:
                result["sheets"][0]["grid_properties"]["row_count"] += 1
        return result

    monkeypatch.setattr(FeishuTableClient, "get", get)
    with pytest.raises(services.ProjectTableSourceError, match="calculated_source_changed"):
        read()
