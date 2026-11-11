---
name: mmos-shared
description: Query MMOS using an employee-delegated read-only CLI.
---

Use `mmos-cli --help`, `mmos-cli schema` and `mmos-cli schema ID` to discover supported commands and parameters.
Create a profile with `mmos-cli profile add work --url https://erp.example.com`.
Run `mmos-cli auth login --no-wait`, open its verification_uri, and confirm the scopes in the ERP Session.
Finish with `mmos-cli auth wait --request-id ID`. Credentials use Windows CurrentUser DPAPI.
Use JSON output for automation. Preserve request IDs when reporting failures. Never print or copy credential files.
Use `--dry-run` for local parameter validation. It makes no network request.
Use `call ID --data @file.json` or `--data -` for JSON input. Conflicting flags and payload values fail.
Employee permissions and object visibility are checked by the server on every call.
If a pairing or refresh response is lost, run auth login again. Logout revokes the current grant remotely.
Exit 12 preserves partial/truncated data. Inspect has_more, next_offset, pages_read and truncated before using paginated results.
