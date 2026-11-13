---
name: mmos-acceptance
description: Read MMOS acceptance records.
---

Use acceptance list with --project-id to scope a project and acceptance get --id for details. Preserve workflow_version and version. Different workflow versions have different actions. Query schema before interpreting fields. Read status and authorization from the server. Review, confirmation and voiding require later enabled operations and ERP Session confirmation where specified.

Start with `mmos-cli schema` and `mmos-cli schema ID`, then query before deciding. Use exact IDs from responses. Do not guess business fields, enum values, required versions or missing records. Stop on version/state conflict and re-read. If enabled write commands are added later, reuse the same idempotency key for the same request and inspect its execution result after uncertainty. Follow server-required ERP Session confirmation for sensitive actions. M1b provides read operations only.

Delegation covers every object currently visible to the employee for each granted operation. Permissions and object scope are rechecked on every call. Handle 403 without widening scopes automatically. Inspect pagination has_more, truncated, pages_read and next_offset. `--page-all --max-pages 10` remains bounded. Exit 12 carries usable partial or truncated results.
