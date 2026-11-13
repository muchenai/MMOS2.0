---
name: mmos-settlement
description: Read MMOS invoices, receipts, receivables and billing requests.
---

Use settlement invoices/receipts/receivables/billing-requests and settlement summary --project-id. Use receivables --outstanding-only to request the server projection. Financially invisible fields remain null. Never convert them to zero or recompute money using binary floating point. File download requires an exact file ID and --output local-path. Server filenames never choose local paths. Existing output files require explicit --overwrite.

Start with `mmos-cli schema` and `mmos-cli schema ID`, then query before deciding. Use exact IDs from responses. Do not guess business fields, enum values, required versions or missing records. Stop on version/state conflict and re-read. For registered M2 writes, use an explicit idempotency key and query `mmos-cli operation result --command-id ID --idempotency-key KEY` after uncertainty. NOT_OBSERVED permits an explicit identical resend with the same key. Never generate a replacement key automatically. Follow server-required ERP Session confirmation for sensitive actions. Login defaults to read scopes. Request write or submit scopes explicitly with `auth login --scopes requirement:read,requirement:write` and review them in the ERP Session.

Delegation covers every object currently visible to the employee for each granted operation. Permissions and object scope are rechecked on every call. Handle 403 without widening scopes automatically. Inspect pagination has_more, truncated, pages_read and next_offset. `--page-all --max-pages 10` remains bounded. Exit 12 carries usable partial or truncated results.
