"""Discover output sources and resolve a single matching sheet or Base view."""

from urllib.parse import urlencode

from ..dto.project_tables import ProjectTableLocator
from ..feishu.table_client import FeishuTableClient
from .project_tables import _base_path, _id, _sheets, fail, parse_project_table_url


def project_table_source_options(url):
    parsed, kind, document, sheet, table, view = parse_project_table_url(url)
    with FeishuTableClient() as client:
        if kind == "wiki":
            node = client.get("wiki/v2/spaces/get_node", {"token": document}).get("node", {})
            document = _id(node.get("obj_token"))
            kind = {"sheet": "sheets", "bitable": "base"}.get(node.get("obj_type"))
        options = []

        def append(label, resource_kind, table_id, view_id=""):
            query = (
                {"sheet": table_id}
                if resource_kind == "SHEETS"
                else {"table": table_id, "view": view_id}
            )
            options.append(
                dict(
                    label=label,
                    resource_kind=resource_kind,
                    document_id=document,
                    table_id=table_id,
                    view_id=view_id,
                    canonical_url=f"https://{parsed.hostname}/{kind}/{document}?{urlencode(query)}",
                )
            )

        if kind == "sheets":
            if not sheet and (table or view):
                fail("invalid_source_url")
            for row in _sheets(client, document):
                identity = _id(row.get("sheet_id"))
                if not sheet or identity == sheet:
                    append(str(row.get("title") or identity), "SHEETS", identity)
            if sheet and not options:
                fail("sheet_not_found")
        elif kind == "base":
            if sheet and not (table or view):
                fail("invalid_source_url")
            tables = client.pages(_base_path(document))
            if table and not any(row.get("table_id") == table for row in tables):
                fail("table_not_found")
            for row in tables:
                table_id = _id(row.get("table_id"))
                if table and table_id != table:
                    continue
                views = client.pages(_base_path(document) + f"/{table_id}/views")
                for candidate in views:
                    view_id = _id(candidate.get("view_id"))
                    if not view or view_id == view:
                        table_name = row.get("name") or table_id
                        view_name = candidate.get("view_name") or view_id
                        append(f"{table_name} / {view_name}", "BASE", table_id, view_id)
            if view and not options:
                fail("view_not_found")
        else:
            fail("unsupported_source")
    if len(options) != len({item["canonical_url"] for item in options}):
        fail("ambiguous_source")
    return options


def resolve_project_output_source(url):
    options = project_table_source_options(url)
    if not options:
        fail("no_source_options")
    if len(options) != 1:
        fail("source_selection_required")
    (selected,) = options
    return ProjectTableLocator(
        selected["resource_kind"],
        selected["document_id"],
        selected["table_id"],
        selected["view_id"],
    )
