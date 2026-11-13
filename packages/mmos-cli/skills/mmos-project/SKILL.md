---
name: mmos-project
description: Read MMOS requirements, applications, projects and trials.
---

Use requirement list/get/available and application list/get/summary for the corresponding visibility ranges. Use trial get with --project-id. Use project +brief --id for independently authorized project, trial, quotation, acceptance and settlement sections. Read each status and read_at. Multiple queries have no shared snapshot. SUBPROJECT trial is not_applicable and must never trigger creation of missing ordinary stages.

Start with `mmos-cli schema` and `mmos-cli schema ID`, then query before deciding. Use exact IDs from responses. Do not guess business fields, enum values, required versions or missing records. Stop on version/state conflict and re-read. For registered M2 writes, use an explicit idempotency key and query `mmos-cli operation result --command-id ID --idempotency-key KEY` after uncertainty. NOT_OBSERVED permits an explicit identical resend with the same key. Never generate a replacement key automatically. Follow server-required ERP Session confirmation for sensitive actions. Login defaults to read scopes. Request write or submit scopes explicitly with `auth login --scopes requirement:read,requirement:write` and review them in the ERP Session.

Delegation covers every object currently visible to the employee for each granted operation. Permissions and object scope are rechecked on every call. Handle 403 without widening scopes automatically. Inspect pagination has_more, truncated, pages_read and next_offset. `--page-all --max-pages 10` remains bounded. Exit 12 carries usable partial or truncated results.

M2 supports requirement create/update/submit/claim, application update/submit/withdraw and project update. Use requirement options for customer IDs and labels. Application writes support ordinary projects. PATCH transmits explicitly supplied fields, including null and false. Query the schema and preserve the current version.

Upload a project file using `mmos-cli file upload --project-id ID --purpose PURPOSE --file PATH --idempotency-key KEY` after explicitly authorizing `file:write`. Read `schema file.upload` for the current purpose list. Uploads stream multipart and return a minimal file receipt. Recover uncertainty with `file upload-result --idempotency-key KEY`, preserving the original bytes, filename, parameters and key. NOT_OBSERVED does not prove the request never ran. Read `mmos-shared` for size/time limits and Session-confirmed cleanup of the employee's unreferenced CLI uploads.
