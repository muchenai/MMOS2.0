"""Resolve and inspect sources without creating business records."""

import csv
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from io import BytesIO, StringIO
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile

from ..attendance_headers import parse_attendance_values
from ..dto.project_tables import (
    OUTPUT_COLUMNS,
    ProjectTableDeletionEvidence,
    ProjectTableLocator,
    ProjectTableRow,
    ProjectTableSnapshot,
    ProjectTableSourceError,
)
from ..feishu.table_client import FeishuTableClient, segment
from .file_validation import validate_upload

HEADER_SCAN_LIMIT = 100


def fail(code):
    raise ProjectTableSourceError(code)


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        fail("invalid_source_identifier")
    return value


def _sheets(client, document):
    result = client.get(f"sheets/v3/spreadsheets/{segment(document)}/sheets/query").get("sheets")
    if not isinstance(result, list) or any(not isinstance(row, dict) for row in result):
        fail("upstream_invalid")
    if all(isinstance(row.get("index"), int) for row in result):
        result = sorted(result, key=lambda row: row["index"])
    return result


def _base_path(document):
    return f"bitable/v1/apps/{segment(document)}/tables"


def _validate(client, locator):
    _id(locator.document_id)
    _id(locator.table_id)
    if locator.kind == "SHEETS":
        found = [
            s for s in _sheets(client, locator.document_id) if s.get("sheet_id") == locator.table_id
        ]
        if len(found) != 1:
            fail("sheet_not_found")
        return found[0]
    if locator.kind != "BASE":
        fail("unsupported_source")
    _id(locator.view_id)
    tables = client.pages(_base_path(locator.document_id))
    if sum(t.get("table_id") == locator.table_id for t in tables) != 1:
        fail("table_not_found")
    views = client.pages(_base_path(locator.document_id) + f"/{segment(locator.table_id)}/views")
    if sum(v.get("view_id") == locator.view_id for v in views) != 1:
        fail("view_not_found")


def parse_project_table_url(url):
    """Local syntax validation shared by strict resolution and explicit discovery."""
    if not isinstance(url, str) or len(url) > 2048:
        fail("invalid_source_url")
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        fail("invalid_source_url")
    if (
        parsed.scheme != "https"
        or parsed.username
        or parsed.password
        or port
        or parsed.fragment
        or not parsed.hostname
        or not re.fullmatch(
            r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:feishu\.cn|larkoffice\.com|larksuite\.com)",
            parsed.hostname,
        )
    ):
        fail("invalid_source_url")
    match = re.fullmatch(r"/(sheets|base|wiki)/([A-Za-z0-9_-]{1,128})/?", parsed.path)
    if not match:
        fail("invalid_source_url")
    query = parse_qs(parsed.query, keep_blank_values=True)

    def param(name):
        values = query.get(name, [])
        if len(values) > 1:
            fail("ambiguous_source")
        return _id(values[0]) if values else ""

    kind, document = match.groups()
    sheet, table, view = param("sheet"), param("table"), param("view")
    return parsed, kind, document, sheet, table, view


def resolve_project_table_source(url):
    _, kind, document, sheet, table, view = parse_project_table_url(url)
    with FeishuTableClient() as client:
        if kind == "wiki":
            node = client.get("wiki/v2/spaces/get_node", {"token": document}).get("node", {})
            document = _id(node.get("obj_token"))
            kind = {"sheet": "sheets", "bitable": "base"}.get(node.get("obj_type"))
        if kind == "sheets":
            if not sheet:
                sheets = _sheets(client, document)
                if not sheets:
                    fail("sheet_not_found")
                if len(sheets) > 1:
                    fail("source_selection_required")
                sheet = _id(sheets[0].get("sheet_id"))
            locator = ProjectTableLocator("SHEETS", document, sheet)
        elif kind == "base":
            if not table and view:
                matches = []
                for candidate in client.pages(_base_path(document)):
                    candidate_id = _id(candidate.get("table_id"))
                    views = client.pages(_base_path(document) + f"/{segment(candidate_id)}/views")
                    if any(v.get("view_id") == view for v in views):
                        matches.append(candidate_id)
                if len(matches) != 1:
                    fail("ambiguous_source")
                table = matches[0]
            if not table:
                tables = client.pages(_base_path(document))
                if not tables:
                    fail("table_not_found")
                table = _id(tables[0].get("table_id"))
            if not view:
                tables = client.pages(_base_path(document))
                if sum(row.get("table_id") == table for row in tables) != 1:
                    fail("table_not_found")
                views = client.pages(_base_path(document) + f"/{segment(table)}/views")
                if not views:
                    fail("view_not_found")
                view = _id(views[0].get("view_id"))
            locator = ProjectTableLocator("BASE", document, table, view)
        else:
            fail("unsupported_source")
        _validate(client, locator)
    return locator


def project_table_source_reference(url):
    """Local-only reference for maintenance reports; does not resolve Wiki nodes."""
    _, kind, document, sheet, table, view = parse_project_table_url(url)
    if not (sheet if kind == "sheets" else view if kind == "base" else sheet or view):
        fail("source_selection_required")
    return kind, document, sheet, table, view


def _column(number):
    result = ""
    while number:
        number, digit = divmod(number - 1, 26)
        result = chr(65 + digit) + result
    return result


def _validate_values(values):
    if not isinstance(values, list):
        fail("upstream_invalid")
    for row in values:
        if not isinstance(row, (list, tuple)):
            fail("upstream_invalid")
        if any(
            value is not None
            and not isinstance(
                value, (str, int, float, bool, Decimal, date, datetime, time, timedelta)
            )
            for value in row
        ):
            fail("upstream_invalid")


def _sheet_cell(value, *, allow_selection=True):
    # Single dropdown selections may be returned as a one-element string list.
    # Do not concatenate multiple choices into an invented project/person name.
    if (
        allow_selection
        and isinstance(value, list)
        and len(value) == 1
        and isinstance(value[0], str)
    ):
        return value[0]
    # Sheets returns styled text segments even with UnformattedValue. Preserve
    # raw numbers/dates; ToString would round numbers and hide the date year.
    if (
        isinstance(value, list)
        and value
        and all(
            isinstance(part, dict)
            and part.get("type") == "text"
            and isinstance(part.get("text"), str)
            for part in value
        )
    ):
        return "".join(part["text"] for part in value)
    if (
        isinstance(value, dict)
        and value.get("type") == "embed-image"
        and isinstance(value.get("fileToken"), str)
        and value["fileToken"]
    ):
        # Images are not numeric facts. A mapped numeric image must fail numeric
        # validation rather than silently becoming an empty/zero value.
        return "[图片附件]"
    return value


def _sheet_range(client, locator, span, render_option):
    data = client.get(
        f"sheets/v2/spreadsheets/{segment(locator.document_id)}/values/{segment(span)}",
        {"valueRenderOption": render_option},
    )
    value_range = data.get("valueRange")
    if not isinstance(value_range, dict):
        fail("upstream_invalid")
    values = value_range.get("values")
    if isinstance(values, list):
        starts_with_header = bool(re.search(r"![A-Z]+1(?::|$)", span))
        values = [
            [
                _sheet_cell(cell, allow_selection=not (starts_with_header and index == 0))
                for cell in row
            ]
            if isinstance(row, (list, tuple))
            else row
            for index, row in enumerate(values)
        ]
    _validate_values(values)
    value_range = {**value_range, "values": values}
    return value_range


def _formula_text(value):
    return isinstance(value, str) and bool(
        value.lstrip().startswith("=")
        or re.match(
            r"\s*(?:IF(?:S|ERROR|NA)?|INDEX|MATCH|[VH]LOOKUP|XLOOKUP|IMPORTRANGE|"
            r"ARRAYFORMULA|SUM(?:IF|IFS|PRODUCT)?|COUNT(?:IF|IFS|A)?|AVERAGE|TEXT|"
            r"DATE|YEAR|MONTH|DAY|FILTER|QUERY|UNIQUE|SORT|SEQUENCE|TRANSPOSE)\s*\(",
            value,
            re.IGNORECASE,
        )
    )


def _output_header_index(values, field_mapping):
    mapping = field_mapping if isinstance(field_mapping, dict) else {}
    candidates = []
    for index, row in enumerate(values[:HEADER_SCAN_LIMIT]):
        names = {str(value).strip() for value in row if value is not None}
        matched = {
            column
            for column in OUTPUT_COLUMNS
            if column in names or isinstance(mapping.get(column), str) and mapping[column] in names
        }
        if matched:
            core = sum(
                bool(matched.intersection(group))
                for group in ({"日期"}, {"工号", "人员类型"}, {"项目名称"})
            )
            candidates.append(((core, len(matched)), index))
    if not candidates:
        fail("output_headers_not_found")
    highest = max(score for score, _ in candidates)
    best = [index for score, index in candidates if score == highest]
    if len(best) != 1:
        fail("ambiguous_output_headers")
    return best[0]


def _parent_record_key(values, field_mapping=None):
    columns = ["人员产出记录标识"]
    if isinstance(field_mapping, dict):
        mapped = field_mapping.get("人员产出记录标识") or field_mapping.get("parent_record_key")
        if isinstance(mapped, str) and mapped.strip() and mapped.strip() not in columns:
            columns.insert(0, mapped.strip())
    raw = None
    for col in columns:
        if col in values and values[col] not in (None, ""):
            raw = values[col]
            break
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw.strip()[:128]
    if isinstance(raw, int) and not isinstance(raw, bool):
        return str(raw)[:128]
    if isinstance(raw, (list, tuple)) and raw:
        parts = []
        for item in raw:
            if isinstance(item, dict):
                if isinstance(item.get("text"), str) and item["text"].strip():
                    parts.append(item["text"].strip())
                elif isinstance(item.get("record_ids"), list) and item["record_ids"]:
                    parts.append(str(item["record_ids"][0]).strip())
            elif isinstance(item, str) and item.strip():
                parts.append(item.strip())
        return "".join(parts)[:128]
    return ""


def _snapshot(values, scope, *, header_profile="OUTPUT", field_mapping=None):
    if header_profile not in {"OUTPUT", "ATTENDANCE"}:
        fail("invalid_header_profile")
    _validate_values(values)
    if header_profile == "ATTENDANCE":
        headers, rows = parse_attendance_values(values)
        return ProjectTableSnapshot(headers, rows, True, scope, ())
    if not values:
        return ProjectTableSnapshot((), (), True, scope, ())
    header_index = _output_header_index(values, field_mapping)
    values = values[header_index:]
    names = [str(value).strip() if value is not None else "" for value in values[0]]
    positions = [(i, name) for i, name in enumerate(names) if name]
    headers = tuple(name for _, name in positions)
    if len(set(headers)) != len(headers):
        fail("invalid_headers")
    rows = []
    for source_row, row in enumerate(values[1:], start=header_index + 2):
        if not any(value is not None and value != "" for value in row):
            continue
        mapped = {name: row[i] if i < len(row) else None for i, name in positions}
        if mapped.get("工号") is not None:
            mapped["工号"] = str(mapped["工号"])
        # Keep full-row evidence before dropping unnamed or trailing cells.
        # Otherwise a malformed business row can look like a standalone title.
        populated_columns = tuple(
            names[i] if i < len(names) and names[i] else f"__unnamed_column_{i + 1}"
            for i, value in enumerate(row)
            if value is not None and value != ""
        )
        rows.append(
            ProjectTableRow(
                "",
                mapped,
                parent_record_key=_parent_record_key(mapped, field_mapping),
                source_row=source_row,
                original_nonempty_columns=populated_columns,
            )
        )
    rows = tuple(rows)
    return ProjectTableSnapshot(headers, rows, True, scope, ())


def read_project_table_source(
    locator,
    date_from=None,
    date_to=None,
    *,
    schema_only=False,
    original_table=False,
    header_profile="OUTPUT",
    field_mapping=None,
):
    if header_profile not in {"OUTPUT", "ATTENDANCE"}:
        fail("invalid_header_profile")
    if date_from is not None or date_to is not None:
        fail("date_filter_not_supported")
    with FeishuTableClient() as client:
        metadata = _validate(client, locator)
        scope = "SCHEMA" if schema_only else "ORIGINAL_TABLE" if original_table else "SOURCE"
        if locator.kind == "SHEETS":
            grid = metadata.get("grid_properties", {})
            columns, count = grid.get("column_count"), grid.get("row_count")
            if (
                not isinstance(columns, int)
                or not isinstance(count, int)
                or not 1 <= columns <= 1000
                or not 1 <= count <= 100000
            ):
                fail("source_too_large")
            values = []
            revisions = []
            ranges_verified = True
            end = min(count, HEADER_SCAN_LIMIT) if schema_only else count
            for start in range(1, end + 1, 1000):
                stop = min(start + 999, end)
                span = f"{locator.table_id}!A{start}:{_column(columns)}{stop}"
                # Cross-sheet and array formulas may expose only their cached
                # top-left value. They can start below a static header, so every
                # data range must be checked before granting deletion evidence.
                probe = _sheet_range(client, locator, span, "Formula")
                if len(probe["values"]) > stop - start + 1 or any(
                    len(row) > columns for row in probe["values"]
                ):
                    fail("upstream_invalid")
                if any(
                    _formula_text(value)
                    and re.search(r"\b(?:IMPORTRANGE|ARRAYFORMULA)\s*\(", value, re.IGNORECASE)
                    for row in probe["values"]
                    for value in row
                ):
                    if header_profile == "OUTPUT" and settings.FEISHU_CALCULATED_SHEET_READ_ENABLED:
                        from .project_table_results import read_calculated_sheet

                        try:
                            return read_calculated_sheet(
                                client,
                                locator,
                                metadata,
                                schema_only=schema_only,
                                scope=scope,
                                field_mapping=field_mapping,
                            )
                        except ProjectTableSourceError as exc:
                            raise ProjectTableSourceError(
                                str(exc), read_mode="CALCULATED"
                            ) from None
                    fail("unsupported_source_formula")
                revisions.append(probe.get("revision"))
                ranges_verified = ranges_verified and probe.get("range") == span
                value_range = _sheet_range(client, locator, span, "UnformattedValue")
                block = value_range["values"]
                revisions.append(value_range.get("revision"))
                ranges_verified = ranges_verified and value_range.get("range") == span
                if len(block) > stop - start + 1 or any(len(row) > columns for row in block):
                    fail("upstream_invalid")
                values.extend(block)
                # APIs may omit trailing empty rows from a block; keep the next
                # block's physical coordinates instead of compacting source rows.
                values.extend([[] for _ in range(stop - start + 1 - len(block))])
            snapshot = _snapshot(
                values, scope, header_profile=header_profile, field_mapping=field_mapping
            )
            if not snapshot.headers:
                fail("invalid_headers")
            if any(_formula_text(header) for header in snapshot.headers):
                fail("source_formula_not_expanded")
            verified = False
            if (
                not schema_only
                and ranges_verified
                and revisions
                and all(
                    isinstance(r, (str, int))
                    and not isinstance(r, bool)
                    and r != ""
                    and r == revisions[0]
                    for r in revisions
                )
            ):
                # An after-read header and grid check bounds the whole-subtable evidence.
                tail_span = locator.table_id + "!A1:" + _column(columns) + "1"
                tail = _sheet_range(client, locator, tail_span, "UnformattedValue")
                after = _validate(client, locator)
                verified = bool(
                    tail.get("revision") == revisions[0]
                    and tail.get("range") == tail_span
                    and tail["values"] == values[:1]
                    and after.get("grid_properties") == metadata.get("grid_properties")
                )
            return ProjectTableSnapshot(
                snapshot.headers,
                () if schema_only else snapshot.rows,
                snapshot.complete,
                snapshot.scope,
                snapshot.errors,
                deletion_verified=verified,
            )
        path = _base_path(locator.document_id) + f"/{segment(locator.table_id)}"
        params = None if original_table else {"view_id": locator.view_id}
        fields = client.pages(path + "/fields", params)
        if any(
            not isinstance(f, dict)
            or not isinstance(f.get("field_name"), str)
            or not f["field_name"].strip()
            for f in fields
        ):
            fail("upstream_invalid")
        headers = tuple(f["field_name"] for f in fields)
        if len(set(headers)) != len(headers):
            fail("invalid_headers")
        records = [] if schema_only else client.pages(path + "/records", params)
    if any(not isinstance(r, dict) or not isinstance(r.get("fields"), dict) for r in records):
        fail("upstream_invalid")
    # Base omits blank cells from each record. Materialize only known source
    # columns so normalization clears blanks but still retains truly absent columns.
    rows = tuple(
        ProjectTableRow(
            _id(r.get("record_id")),
            (materialized := {**dict.fromkeys(headers), **r["fields"]}),
            parent_record_key=_parent_record_key(materialized, field_mapping),
        )
        for r in records
    )
    return ProjectTableSnapshot(
        headers, rows, True, scope, (), original_table_verified=original_table and not schema_only
    )


def verify_project_table_records(locator, record_ids):
    if locator.kind != "BASE":
        fail("unsupported_source")
    _id(locator.document_id)
    _id(locator.table_id)
    ids = tuple(dict.fromkeys(_id(key) for key in record_ids))
    absent, unresolved = [], []
    with FeishuTableClient() as client:
        for start in range(0, len(ids), 100):
            batch = ids[start : start + 100]
            data = client.batch_get_records(locator.document_id, locator.table_id, batch)
            records, forbidden, missing = (
                data.get(k) for k in ("records", "forbidden_record_ids", "absent_record_ids")
            )
            if not all(isinstance(v, list) for v in (records, forbidden, missing)):
                fail("upstream_invalid")
            present = [_id(r.get("record_id")) for r in records if isinstance(r, dict)]
            accounted = present + forbidden + missing
            if (
                len(present) != len(records)
                or len(set(accounted)) != len(accounted)
                or set(accounted) != set(batch)
            ):
                fail("incomplete_record_evidence")
            absent.extend(missing)
            unresolved.extend(forbidden)
    return ProjectTableDeletionEvidence(tuple(absent), tuple(unresolved))


def inspect_project_output_file(
    storage_key,
    original_name,
    sheet_name="",
    *,
    field_mapping=None,
    file_id=None,
):
    from pathlib import PurePath

    from .file_locations import open_file_object

    extension = PurePath(original_name).suffix.lower()
    if extension not in {".csv", ".xlsx"}:
        fail("unsupported_output_file")
    try:
        stream = (
            open_file_object(file_id)
            if file_id is not None
            else default_storage.open(storage_key, "rb")
        )
        with stream:
            data = stream.read(20 * 1024 * 1024 + 1)
        if extension == ".csv" and not data:
            fail("empty_output_file")
        validate_upload(SimpleUploadedFile(original_name, data))
        if extension == ".csv":
            if sheet_name:
                fail("worksheet_not_found")
            values = list(csv.reader(StringIO(data.decode("utf-8-sig")), strict=True))
        else:
            from openpyxl import load_workbook

            book = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
            try:
                if any(
                    sheet.max_row > 100000
                    or sheet.max_column > 1000
                    or sheet.max_row * sheet.max_column > 2000000
                    for sheet in book
                ):
                    fail("source_too_large")
                worksheets = [
                    (sheet.title, list(sheet.iter_rows(values_only=True))) for sheet in book
                ]
                populated = [
                    (name, rows)
                    for name, rows in worksheets
                    if any(any(v is not None and str(v).strip() for v in row) for row in rows)
                ]
                if sheet_name:
                    selected = [rows for name, rows in worksheets if name == sheet_name]
                    if len(selected) != 1:
                        fail("worksheet_not_found")
                    values = selected[0]
                else:
                    if not populated:
                        fail("empty_output_file")
                    if len(populated) != 1:
                        fail("worksheet_selection_required")
                    values = populated[0][1]
                values = [list(row) for row in values]
                while values and all(v is None for v in values[-1]):
                    values.pop()
            finally:
                book.close()
        if not any(any(v is not None and str(v).strip() for v in row) for row in values):
            fail("empty_output_file")
        return _snapshot(values, "FILE", field_mapping=field_mapping)
    except ProjectTableSourceError:
        raise
    except Exception:
        fail("invalid_output_file")
