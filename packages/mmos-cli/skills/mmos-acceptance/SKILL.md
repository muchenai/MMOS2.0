---
name: mmos-acceptance
description: Read MMOS acceptance records.
---

Use acceptance list with --project-id to scope a project and acceptance get --id for details. Preserve workflow_version and version. Different workflow versions have different actions. Query schema before interpreting fields. Read status and authorization from the server. The Session-confirmed acceptance.confirm, acceptance.customer-return and acceptance.void operations currently require workflow_version=1.

Start with `mmos-cli schema` and `mmos-cli schema ID`, then query before deciding. Use exact IDs from responses. Do not guess business fields, enum values, required versions or missing records. Stop on version/state conflict and re-read. For registered M2 writes, use an explicit idempotency key and query `mmos-cli operation result --command-id ID --idempotency-key KEY` after uncertainty. NOT_OBSERVED does not prove no execution. An explicit resend must preserve the identical request and key. Never generate a replacement key automatically. Follow server-required ERP Session confirmation for sensitive actions. Login requests all enabled CLI operations by default, subject to the employee’s current permissions and web consent. Use `auth login --scopes all:read` for ordinary read-only access or pass a narrower list.

Delegation covers every object currently visible to the employee for each granted operation. Permissions and object scope are rechecked on every call. Handle 403 without widening scopes automatically. Inspect pagination has_more, truncated, pages_read and next_offset. `--page-all --max-pages 10` remains bounded. Exit 12 carries usable partial or truncated results.

M2 supports acceptance create/update/submit/withdraw through the existing workflow version services. Monetary amounts are decimal strings. Preserve omitted fields in PATCH and use the manifest key constraints and identity mapping.


For Session-confirmed operations, run `mmos-cli operation plan --command-id ID --data @payload.json` (exit 10), then `mmos-cli operation get --id UUID`. Review the server-provided impact and confirmation_url in the ERP Session, confirm explicitly, and run `mmos-cli operation execute --id UUID --idempotency-key KEY`. Session confirmation does not prove a human is present. There is no `--yes` bypass. Confirmation only marks the plan confirmed. Execution is a separate explicit request. The default TTL is five minutes and confirmation does not extend it.

Preserve the original command ID, plan ID and idempotency key after `EXECUTION_OUTCOME_UNKNOWN` (exit 6). Query `mmos-cli operation result --command-id ID --idempotency-key KEY` directly, including after the plan is expired or consumed, or after reauthorizing with a replacement grant. NOT_OBSERVED does not prove no execution. Only explicitly resend the original plan/request and key. Never automatically retry or replace the key. Do not save credentials or business payloads in recovery files. Read schema availability, reason_code, Chinese reason and each independent scope. Handle not_enabled without execution. Request necessary scopes explicitly.

Use a decimal string for monetary amounts and preserve omitted versus null fields. Read server evidence, members, downstream effects and the exact fixed decision in the plan. For workflow_version values outside the command restriction, review the available ERP workflow.
