---
name: mmos-approval
description: Read employee-visible MMOS approval tasks.
---

Use approval list --tab PENDING, HANDLED or INITIATED and approval get --id. approval count also includes startup, operating and signing work items from the domain service. Its count can differ from approval list count. Treat unknown task types as safe display-only records. work +today combines current employee-visible pending approvals and an independently authorized project summary. Read partial and every section status before acting.

Start with `mmos-cli schema` and `mmos-cli schema ID`, then query before deciding. Use exact IDs from responses. Do not guess business fields, enum values, required versions or missing records. Stop on version/state conflict and re-read. For registered M2 writes, use an explicit idempotency key and query `mmos-cli operation result --command-id ID --idempotency-key KEY` after uncertainty. NOT_OBSERVED does not prove no execution. An explicit resend must preserve the identical request and key. Never generate a replacement key automatically. Follow server-required ERP Session confirmation for sensitive actions. Login defaults to read scopes. Request write or submit scopes explicitly with `auth login --scopes requirement:read,requirement:write` and review them in the ERP Session.

Delegation covers every object currently visible to the employee for each granted operation. Permissions and object scope are rechecked on every call. Handle 403 without widening scopes automatically. Inspect pagination has_more, truncated, pages_read and next_offset. `--page-all --max-pages 10` remains bounded. Exit 12 carries usable partial or truncated results.
work +today project summary covers all projects currently visible to the employee. Each section uses its own scope and live domain authorization.


For Session-confirmed operations, run `mmos-cli operation plan --command-id ID --data @payload.json` (exit 10), then `mmos-cli operation get --id UUID`. Review the server-provided impact and confirmation_url in the ERP Session, confirm explicitly, and run `mmos-cli operation execute --id UUID --idempotency-key KEY`. Session confirmation does not prove a human is present. There is no `--yes` bypass. Confirmation only marks the plan confirmed. Execution is a separate explicit request. The default TTL is five minutes and confirmation does not extend it.

Preserve the original command ID, plan ID and idempotency key after `EXECUTION_OUTCOME_UNKNOWN` (exit 6). Query `mmos-cli operation result --command-id ID --idempotency-key KEY` directly, including after the plan is expired or consumed, or after reauthorizing with a replacement grant. NOT_OBSERVED does not prove no execution. Only explicitly resend the original plan/request and key. Never automatically retry or replace the key. Do not save credentials or business payloads in recovery files. Read schema availability, reason_code, Chinese reason and each independent scope. Handle not_enabled without execution. Request necessary scopes explicitly.

Use `approval review --task-id ID --version N --decision approve|return` to read the real task and obtain the fixed plan command. Only PROJECT_INITIATION, PROJECT_QUOTATION and PROJECT_ACCEPTANCE map to approval.application, approval.quotation and approval.acceptance approve/return. Each of the six operations has an independent scope. Pass task_id and version in the plan payload, and acceptance periods when applicable. The server checks the real task type again. Other work items remain display-only.
