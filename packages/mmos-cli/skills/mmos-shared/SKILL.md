---
name: mmos-shared
description: Query MMOS using an employee-delegated CLI.
---

Use `mmos-cli --help`, `mmos-cli schema` and `mmos-cli schema ID` to discover supported commands and parameters.
Create a profile with `mmos-cli profile add work --url https://erp.example.com`.
Run `mmos-cli auth login --no-wait`, open its verification_uri, and confirm the scopes in the ERP Session.
Finish with `mmos-cli auth wait --request-id ID`. Credentials use Windows CurrentUser DPAPI.
Use JSON output for automation. Preserve request IDs when reporting failures. Never print or copy credential files.
Use `--dry-run` for local parameter validation. It makes no network request.
Use `call ID --data @file.json` or `--data -` for JSON input. Conflicting flags and payload values fail.
For `file.upload`, use multipart flags with either `file upload` or `call file.upload`. Supply `--project-id ID --purpose PURPOSE --file PATH --idempotency-key KEY`. Request `file:write` explicitly during login. The default login scopes remain read-only.
Employee permissions and object visibility are checked by the server on every call.
If a pairing or refresh response is lost, run auth login again. Logout revokes the current grant remotely.
Exit 12 preserves partial/truncated data. Inspect has_more, next_offset, pages_read and truncated before using paginated results.

Start with `mmos-cli schema` and `mmos-cli schema ID`, then query before deciding. Use exact IDs from responses. Do not guess business fields, enum values, required versions or missing records. Stop on version/state conflict and re-read. For registered M2 writes, use an explicit idempotency key and query `mmos-cli operation result --command-id ID --idempotency-key KEY` after uncertainty. NOT_OBSERVED permits an explicit identical resend with the same key. Never generate a replacement key automatically. Follow server-required ERP Session confirmation for sensitive actions. Login defaults to read scopes. Request write or submit scopes explicitly with `auth login --scopes requirement:read,requirement:write` and review them in the ERP Session.

Delegation covers every object currently visible to the employee for each granted operation. Permissions and object scope are rechecked on every call. Handle 403 without widening scopes automatically. Inspect pagination has_more, truncated, pages_read and next_offset. `--page-all --max-pages 10` remains bounded. Exit 12 carries usable partial or truncated results.

The bundled manifest currently registers 44 operations and 19 scopes. `file.upload` uses its manifest revision, `file:write` scope and `upload_receipt` idempotency mode. It streams the local file and preflights a global 20 MiB limit. The server validates actual contents and enforces image 2 MiB and document 20 MiB limits plus project/purpose permissions. Available CLI purposes are EVIDENCE, ACCEPTANCE, PROFIT, SIGNING and INVOICE. EVIDENCE requires an image. OUTPUT is excluded.

An upload can have succeeded when its response is lost. Preserve `file.upload`, the original key, file bytes, filename, project and purpose. Run `mmos-cli file upload-result --idempotency-key KEY` to query the dedicated upload receipt. `mmos-cli operation result --command-id file.upload --idempotency-key KEY` uses the same upload lookup. NOT_OBSERVED does not establish that the upload never executed. An explicit resend must keep the identical request and original key. Never automatically generate a replacement key or retry an upload. A conflict requires reviewing the original request. Connection and idle limits are 15 seconds, with a 120-second total limit.

Successful uploads return a minimal file receipt. Newly uploaded CLI files can become cleanup candidates after 24 hours READY with no business reference. The employee must confirm a specific file in the ERP Session at `/cli/files`. Current project/purpose permissions apply. Background deletion runs only after confirmation, and DELETE_FAILED remains visible. Previously uploaded Web files and historical files are outside this cleanup workflow.
