---
name: mmos-quotation
description: Read MMOS quotations and their current context.
---

Use quotation list/get/context. Context takes --project-id. Preserve project_type, source_type, source_application_id, versions, currency and monetary strings. Domain can_* capabilities describe a current snapshot. effective_actions is intersected with delegated scopes. M2 writes require explicitly granted write or submit scopes. Do not infer permission to create, submit or review from displayed capabilities.

Start with `mmos-cli schema` and `mmos-cli schema ID`, then query before deciding. Use exact IDs from responses. Do not guess business fields, enum values, required versions or missing records. Stop on version/state conflict and re-read. For registered M2 writes, use an explicit idempotency key and query `mmos-cli operation result --command-id ID --idempotency-key KEY` after uncertainty. NOT_OBSERVED permits an explicit identical resend with the same key. Never generate a replacement key automatically. Follow server-required ERP Session confirmation for sensitive actions. Login requests all enabled CLI operations by default, subject to the employee’s current permissions and web consent. Use `auth login --scopes all:read` for ordinary read-only access or pass a narrower list.

Delegation covers every object currently visible to the employee for each granted operation. Permissions and object scope are rechecked on every call. Handle 403 without widening scopes automatically. Inspect pagination has_more, truncated, pages_read and next_offset. `--page-all --max-pages 10` remains bounded. Exit 12 carries usable partial or truncated results.

M2 supports quotation create/update/submit for ordinary projects. Create produces a draft on workflow v2. Use decimal strings for money. The outer key must equal the domain idempotency_key wherever the manifest declares identity mapping.
