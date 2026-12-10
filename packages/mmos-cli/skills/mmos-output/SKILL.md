---
name: mmos-output
description: Read and manage MMOS project output sources, records, metrics, sync jobs, and person types.
---

Use `mmos-cli schema --domain output --list` to discover all registered output commands, and `mmos-cli schema ID` to inspect exact parameter bounds before executing.

Use `mmos-cli output +summary --project-id ID [--date-from YYYY-MM-DD] [--date-to YYYY-MM-DD]` to inspect output configuration, summary, core metrics, recent sync jobs, and data issues in one bounded command. Inspect each part's `status` and `read_at`; exit code 12 indicates partial/truncated sections.

Read operations require `output:read`:
- Configuration & mapping preview: `output config get`, `output config preview`, `output config source-options`, `output sources list`, `output sources project-options`.
- Records & jobs: `output projects list/get`, `output records list`, `output person-records list`, `output personnel-history`, `output jobs list/get`, `output summary`, `output workspace`, `output notices list`.
- Metrics & person types: `output metrics get`, `output metrics data-issues`, `output metrics person-type-issues`, `output person-types list`, `output person-types reclassification-projects`.

Ordinary writes require `output:write` and an explicit `--idempotency-key KEY`:
- `output config save`, `output config metric-basis update`, `output notices read`, `output person-types create/update`, `output person-types reclassification preview`.

Session-confirmed sensitive mutations require `operation plan` -> ERP Session confirmation -> `operation execute`:
- `output.sync-request.create` (`output:sync:submit`) — initiates historical output batch backfill/sync requests.
- `output.person-types.reclassification.confirm` (`output:reclassify:confirm`) — bulk reclassifies historical output records and triggers operating recalculation.

Always preserve current `version` from live reads and stop on `409 STATE_CONFLICT` or `PLAN_STALE`.
