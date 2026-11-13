---
name: mmos-approval
description: Read employee-visible MMOS approval tasks.
---

Use approval list --tab PENDING, HANDLED or INITIATED and approval get --id. approval count also includes startup, operating and signing work items from the domain service. Its count can differ from approval list count. Treat unknown task types as safe display-only records. work +today combines current employee-visible pending approvals and an independently authorized project summary. Read partial and every section status before acting.

Start with `mmos-cli schema` and `mmos-cli schema ID`, then query before deciding. Use exact IDs from responses. Do not guess business fields, enum values, required versions or missing records. Stop on version/state conflict and re-read. For registered M2 writes, use an explicit idempotency key and query `mmos-cli operation result --command-id ID --idempotency-key KEY` after uncertainty. NOT_OBSERVED permits an explicit identical resend with the same key. Never generate a replacement key automatically. Follow server-required ERP Session confirmation for sensitive actions. Login defaults to read scopes. Request write or submit scopes explicitly with `auth login --scopes requirement:read,requirement:write` and review them in the ERP Session.

Delegation covers every object currently visible to the employee for each granted operation. Permissions and object scope are rechecked on every call. Handle 403 without widening scopes automatically. Inspect pagination has_more, truncated, pages_read and next_offset. `--page-all --max-pages 10` remains bounded. Exit 12 carries usable partial or truncated results.
work +today project summary covers all projects currently visible to the employee. Each section uses its own scope and live domain authorization.
