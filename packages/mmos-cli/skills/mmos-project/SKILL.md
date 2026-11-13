---
name: mmos-project
description: Read MMOS requirements, applications, projects and trials.
---

Use requirement list/get/available and application list/get/summary for the corresponding visibility ranges. Use trial get with --project-id. Use project +brief --id for independently authorized project, trial, quotation, acceptance and settlement sections. Read each status and read_at. Multiple queries have no shared snapshot. SUBPROJECT trial is not_applicable and must never trigger creation of missing ordinary stages.

Start with `mmos-cli schema` and `mmos-cli schema ID`, then query before deciding. Use exact IDs from responses. Do not guess business fields, enum values, required versions or missing records. Stop on version/state conflict and re-read. If enabled write commands are added later, reuse the same idempotency key for the same request and inspect its execution result after uncertainty. Follow server-required ERP Session confirmation for sensitive actions. M1b provides read operations only.

Delegation covers every object currently visible to the employee for each granted operation. Permissions and object scope are rechecked on every call. Handle 403 without widening scopes automatically. Inspect pagination has_more, truncated, pages_read and next_offset. `--page-all --max-pages 10` remains bounded. Exit 12 carries usable partial or truncated results.
