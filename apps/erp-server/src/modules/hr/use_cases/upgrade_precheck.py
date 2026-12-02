"""Controlled PostgreSQL snapshots and schema-independent upgrade comparisons."""

import csv
import hashlib
import hmac
import json
import os
import secrets
import subprocess
from collections import Counter
from datetime import date
from pathlib import Path

from django.core.serializers.json import DjangoJSONEncoder
from psycopg import sql


def protect_directory(path):
    path = Path(path).resolve()
    path.mkdir(mode=0o700, parents=True, exist_ok=False)
    if os.name == "nt":
        identity = subprocess.run(
            ["whoami", "/user", "/fo", "csv", "/nh"], check=True, capture_output=True, text=True
        )
        sid = next(csv.reader(identity.stdout.strip().splitlines()))[1]
        subprocess.run(
            [
                "icacls",
                str(path),
                "/inheritance:r",
                "/grant:r",
                f"*{sid}:(OI)(CI)F",
                "*S-1-5-18:(OI)(CI)F",
            ],
            check=True,
            capture_output=True,
        )
    else:
        path.chmod(0o700)
    return path


def write_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, cls=DjangoJSONEncoder), encoding="utf-8"
    )
    temporary.replace(path)


def _digest(value, key):
    payload = json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), cls=DjangoJSONEncoder
    )
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


def capture_inventory(connection, key, *, baseline=None):
    """Compare physical columns present in both versions, including migration-era schemas."""
    result, rows_by_table = {}, {}
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' ORDER BY table_name, ordinal_position"
        )
        columns = {}
        for table, column in cursor.fetchall():
            columns.setdefault(table, []).append(column)
        for table, actual_columns in columns.items():
            if table == "django_migrations":
                continue
            selected = [
                column
                for column in (
                    baseline[table]["columns"] if baseline and table in baseline else actual_columns
                )
                if column in actual_columns
            ]
            cursor.execute(
                sql.SQL("SELECT {} FROM {}").format(
                    sql.SQL(", ").join(map(sql.Identifier, selected)), sql.Identifier(table)
                )
            )
            values = [dict(zip(selected, row, strict=True)) for row in cursor.fetchall()]
            rows_by_table[table] = values
            row_hashes = Counter(_digest(row, key) for row in values)
            result[table] = {
                "columns": actual_columns,
                "compared_columns": selected,
                "count": len(values),
                "rows": dict(row_hashes),
            }
        cursor.execute("SELECT app, name FROM django_migrations ORDER BY app, name")
        migrations = [list(row) for row in cursor.fetchall()]
    versions = []
    for table, rows in rows_by_table.items():
        for row in rows:
            for field in ("mapping_version", "source_version", "mapping_digest", "parser_version"):
                details = row.get("details") if isinstance(row.get("details"), dict) else {}
                value = row.get(field, details.get(field))
                if isinstance(value, (str, int)) and not isinstance(value, bool):
                    versions.append({"table": table, "field": field, "value": value})
    return {
        "tables": result,
        "migrations": migrations,
        "source_mapping_versions": versions,
        "precheck": precheck_rows(rows_by_table),
    }


def precheck_rows(tables):
    """Report counts and opaque object references. Raw PII remains only in the backup."""
    issues = []
    checks = {
        name: {"checked": 0, "review_required": 0}
        for name in (
            "identity",
            "recruitment_number",
            "number_occupancy",
            "status",
            "assignment_references",
            "dates",
            "accounts",
            "contracts",
            "project_relations",
            "subsidies",
            "attachment_ownership",
        )
    }

    def flag(area, table, row, code):
        checks[area]["review_required"] += 1
        # Numeric technical IDs only. Session keys and personal source keys are excluded.
        object_id = row.get("id", row.get("person_id"))
        issues.append(
            {
                "area": area,
                "table": table,
                "id": object_id if type(object_id) is int else None,
                "code": code,
            }
        )

    people = {row.get("person_id", row.get("id")): row for row in tables.get("person", [])}
    owner_tables = {
        "person_id": "person",
        "candidate_id": "candidate",
        "onboarding_id": "pending_onboarding",
        "receipt_id": "hr_onboardingmaterialreceipt",
        "intake_id": "hr_onboardingmaterialintake",
        "offer_source_id": "hr_onboardingmaterialoffersource",
        "contract_id": "employment_contract",
    }
    owner_ids = {
        field: {
            value
            for row in tables.get(table, [])
            if (value := _reference_id(row.get("person_id" if table == "person" else "id")))
            is not None
        }
        for field, table in owner_tables.items()
    }
    seen = {}
    for table, rows in tables.items():
        for row in rows:
            details = row.get("details") if isinstance(row.get("details"), dict) else {}
            if table == "person":
                checks["identity"]["checked"] += 1
                checks["status"]["checked"] += 1
                number = row.get("employee_no")
                if not number:
                    flag("identity", table, row, "employee_number_missing")
                elif ("employee", number) in seen:
                    flag("number_occupancy", table, row, "employee_number_duplicate")
                else:
                    seen["employee", number] = True
                checks["number_occupancy"]["checked"] += 1
                if not row.get("employment_status"):
                    flag("status", table, row, "employment_status_unconfirmed")
            if "external_work_subject" in table:
                checks["number_occupancy"]["checked"] += 1
                code = row.get("subject_code")
                if not code or ("external", code) in seen:
                    flag("number_occupancy", table, row, "external_number_missing_or_duplicate")
                seen["external", code] = True
            if table == "candidate":
                checks["recruitment_number"]["checked"] += 1
                number = details.get("recruitment_number")
                if not isinstance(number, str) or not number or ("recruitment", number) in seen:
                    flag(
                        "recruitment_number", table, row, "recruitment_number_missing_or_duplicate"
                    )
                if isinstance(number, str):
                    seen["recruitment", number] = True
            if table == "employment_assignment":
                checks["assignment_references"]["checked"] += 1
                if row.get("person_id") not in people or any(
                    row.get(field) is None for field in ("organization_id", "position_id")
                ):
                    flag("assignment_references", table, row, "assignment_reference_missing")
            for field, value in {**details, **row}.items():
                if field.endswith(("_date", "_on")) and value:
                    checks["dates"]["checked"] += 1
                    try:
                        parsed = (
                            value
                            if isinstance(value, date)
                            else date.fromisoformat(str(value)[:10])
                        )
                        if parsed.year < 1900:
                            raise ValueError
                    except ValueError:
                        flag("dates", table, row, "business_date_unverified")
            if "person_mapping" in table:
                checks["accounts"]["checked"] += 1
                person = people.get(row.get("person_id"))
                if person is None or row.get("employee_no_snapshot") != person.get("employee_no"):
                    flag("accounts", table, row, "account_employee_binding_unverified")
            if table == "employment_contract":
                checks["contracts"]["checked"] += 1
                person_id = _reference_id(details.get("person_id"))
                terms = details.get("terms") if isinstance(details.get("terms"), dict) else {}
                if person_id not in people or not terms.get("term_type"):
                    flag("contracts", table, row, "contract_owner_or_term_unverified")
            if table == "project_member":
                checks["project_relations"]["checked"] += 1
                subject = row.get("external_subject_id")
                active = row.get("status") == "ACTIVE" and not row.get("exited_at")
                if (
                    subject
                    and active
                    and ("project", subject) in seen
                    and seen["project", subject] != row.get("project_id")
                ):
                    flag("project_relations", table, row, "external_project_conflict")
                if subject and active:
                    seen["project", subject] = row.get("project_id")
            if "subsid" in table or "payable" in table:
                checks["subsidies"]["checked"] += 1
                if details and not any(
                    details.get(field) for field in ("person_id", "onboarding_id", "candidate_id")
                ):
                    flag("subsidies", table, row, "payable_owner_unverified")
            attachments = (
                row.get("attachment_paths")
                or row.get("storage_path")
                or details.get("attachments")
                or details.get("pdf_path")
            )
            if attachments:
                checks["attachment_ownership"]["checked"] += 1
                if not any(
                    _reference_id(row.get(field) or details.get(field)) in ids
                    for field, ids in owner_ids.items()
                ):
                    flag("attachment_ownership", table, row, "attachment_owner_unverified")
    return {
        "areas": checks,
        "issues": issues,
        "state": "REVIEW_REQUIRED" if issues else "NO_DETECTED_ISSUES",
    }


def _reference_id(value):
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdigit() and int(value) > 0:
        return int(value)
    return None


def compare_inventories(before, after):
    differences = []
    for table, baseline in before["tables"].items():
        current = after["tables"].get(table)
        if current is None:
            differences.append(
                {"table": table, "kind": "removed_table", "before_count": baseline["count"]}
            )
            continue
        removed = set(baseline["columns"]) - set(current["columns"])
        if removed:
            differences.append(
                {"table": table, "kind": "removed_columns", "columns": sorted(removed)}
            )
        previous_rows, current_rows = Counter(baseline["rows"]), Counter(current["rows"])
        removed_rows, added_rows = previous_rows - current_rows, current_rows - previous_rows
        if removed_rows or added_rows:
            differences.append(
                {
                    "table": table,
                    "kind": "data_changed",
                    "before_count": baseline["count"],
                    "after_count": current["count"],
                    "removed_or_changed": sum(removed_rows.values()),
                    "added_or_changed": sum(added_rows.values()),
                }
            )
    return {
        "state": "DIFFERENCES_REQUIRE_REVIEW" if differences else "NO_EXISTING_DATA_DIFFERENCES",
        "differences": differences,
        "new_tables": sorted(set(after["tables"]) - set(before["tables"])),
        "new_columns": {
            table: sorted(set(value["columns"]) - set(before["tables"][table]["columns"]))
            for table, value in after["tables"].items()
            if table in before["tables"]
            and set(value["columns"]) - set(before["tables"][table]["columns"])
        },
        "applied_migrations": [
            migration for migration in after["migrations"] if migration not in before["migrations"]
        ],
    }


def pg_tool(name, config, *, container=None, extra=(), input_file=None, output_file=None):
    env = {**os.environ, "PGPASSWORD": config["PASSWORD"]}
    command = [
        name,
        "-h",
        config["HOST"] or "127.0.0.1",
        "-p",
        str(config["PORT"] or 5432),
        "-U",
        config["USER"],
        "-d",
        config["NAME"],
        *extra,
    ]
    if container:
        command = [
            "docker",
            "exec",
            "-i",
            "-e",
            "PGPASSWORD",
            container,
            name,
            "-h",
            "127.0.0.1",
            "-p",
            "5432",
            "-U",
            config["USER"],
            "-d",
            config["NAME"],
            *extra,
        ]
    with (
        open(input_file or os.devnull, "rb") as source,
        open(output_file or os.devnull, "wb") as target,
    ):
        process = subprocess.run(
            command, env=env, stdin=source, stdout=target, stderr=subprocess.PIPE, timeout=600
        )
    if process.returncode:
        raise RuntimeError(f"{name}_failed")


def new_snapshot_key():
    return secrets.token_hex(32)
