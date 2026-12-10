---
name: mmos-attendance
description: Read and manage MMOS PM monthly attendance, responsibility scopes, duplicates, and part-time settlements.
---

Use `mmos-cli schema --domain attendance --list` to discover all monthly attendance and part-time settlement commands.

Use `mmos-cli attendance +month --month YYYY-MM [--owner-pm-id ID]` to inspect capabilities, monthly attendance records, person summaries, and duplicate flags in one bounded shortcut.

PM Monthly Attendance:
- Reads (`attendance:read`): `attendance project effective`, `attendance months capabilities/owners/targets/roster/summary/duplicates/list/get/effective/effective-targets/changes`, `attendance month-change get`, `attendance scopes options/list`.
- Ordinary writes (`attendance:write`, require `--idempotency-key`): `attendance months ensure`, `attendance month-change create` (UUID idempotency key), `attendance month-change preview`, `attendance month-change retry` (UUID idempotency key), `attendance scopes create/update`.
- Session-confirmed sensitive mutations (`operation plan` -> ERP Session confirm -> `operation execute`): `attendance.month-change.confirm`, `attendance.month-change.cancel`, `attendance.months.fill`, `attendance.month-effective.edit` (`attendance:submit`), and `attendance.months.duplicates.reconcile` (`attendance:reconcile`).

Part-Time Settlements:
- Reads (`part-time-settlement:read`): `part-time-settlement list/get`, `part-time-settlement lines list`, `part-time-settlement line candidates/remark`, `part-time-settlement history confirmation`, and binary attachment download `part-time-settlement attachment download --record-id ID --attachment-index N --output PATH`.
- Sensitive identity reveal (`part-time-settlement:identity:read`, NOT included in default login or `all:read` presets): explicitly request during `auth login --scopes part-time-settlement:identity:read` before running `part-time-settlement line identity`. Never log or store revealed identity numbers in scratch files.
- Writes: `part-time-settlement refresh` (`part-time-settlement:write`, returns exit code 11 when async history sync is accepted), `part-time-settlement retry-processing`, and Session-confirmed `part-time-settlement.line.link` (`part-time-settlement:link`).
