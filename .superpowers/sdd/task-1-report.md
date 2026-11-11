# Task 1 backend report

## Delivered

- IAM device pairing with 5-minute expiry, confirmation code, bounded scopes and Session/CSRF consent.
- Hash-only device/access/refresh credentials. Single-use claim and rotating refresh are serialized with PostgreSQL row locks. Reusing a consumed refresh durably revokes its entire grant.
- 15-minute access lifetime and absolute 8-hour grant/refresh lifetime. Grant/device deployment identity is persisted and checked against `MMOS_CLI_INSTANCE_ID`. Missing deployment identity disables issuance.
- Public shared `validate_interactive_identity` preserves all existing Session identity predicates. CLI checks current user activity/auth_version, Feishu binding/app/tenant/LoginGrant, integration-principal exclusion and employment cutoff on every authenticated call.
- Bearer is limited to the new CLI/assistant endpoints. Browser business routes retain Session auth. CLI Session management/consent rejects mixed Session+Authorization. Credential endpoints reject attached Session cookies.
- Employee grant list, individual/all revocation, refresh-based logout after access expiry, and device-secret cancellation for lost claim responses.
- Explicit three-command read registry. Domain services own live object permissions. Dedicated versioned output fields prevent browser DTO expansion leaking new fields. `effective_actions` is empty because M0 grants no writes.
- Registered commands, request/revision validation, bounded pagination, safe error envelope and correlation IDs. Security audit uses the audit public service. Shared Redis counters bound creation, polling and refresh requests.
- New migrations `0031_cli_delegated_credentials` and `0032_cli_instance_binding`. Existing applied migrations were preserved.
- Deterministic manifest exported with OpenAPI and drift-checked by `pnpm contracts:check`. Generated OpenAPI and API client updated. `.env.example` and Compose pass through the required deployment identifier.

## Stable protocol

All responses use `{ok,data?,command?,error?,meta:{request_id,contract_version:"1"}}`. Errors contain `{type,code,retryable,hint}`. The generated OpenAPI exposes typed authorization response data and error responses.

Under `/api/v1/iam/cli`.

- `POST /device-requests` accepts `{device_name,scopes}`. Allowed scopes are `project:read` and `quotation:read`. Returns id/device_secret/verification_code/verification_uri/expires_at/instance_id/interval=2. `verification_uri` is a relative UI URL `/cli/authorize?request_id=<uuid>`.
- `GET /device-requests/{device_id}/consent` uses Session and returns device details plus `object_scope:"all_visible_objects"`.
- `POST /device-requests/{device_id}/consent` uses Session+CSRF with `{approved,scopes}`. Approved scopes must be a nonempty subset of requested scopes.
- `POST /device-requests/{device_id}/token` and `/cancel` accept `{device_secret}`. Token exchange returns access_token/refresh_token/grant_id/instance_id and ISO expiry timestamps. Claim occurs once.
- `POST /tokens/refresh` accepts `{refresh_token}` and rotates both credentials. Consumed refresh returns `REFRESH_REUSED` and revokes the grant.
- `GET /session` uses Bearer and returns instance_id, actor and grant.
- `POST /logout` accepts either Bearer plus `{}`, or `{refresh_token}` without Authorization. It revokes the presented grant.
- `GET /grants`, `POST /grants/{grant_id}/revoke`, `POST /grants/revoke-all` use employee Session. Writes require CSRF.

Under `/api/v1/assistant`.

- `GET /commands`, `GET /commands/{command_id}/schema`, `POST /commands/{command_id}/invoke` use Bearer only.
- Invoke accepts `{params,operation_revision?:"1"}`. Unsupported supplied revision returns CONTRACT_MISMATCH.
- `project.list` accepts optional search, offset (0..100000), limit (1..100, default50). Output includes count/items/has_more/next_offset/truncated/pages_read.
- `project.get` accepts `{id:positive_integer}`.
- `quotation.context` accepts `{project_id:positive_integer}`.
- Unknown commands, extra params and write scopes are rejected. All three invoke through annotation public services.

## Actual TDD and verification evidence

Environment used Python3.13.13 with isolated PostgreSQL18 at 127.0.0.1:55438 and Redis8 at 127.0.0.1:56389, configured by `.superpowers/sdd/test-env.ps1`.

- Clean initial red run had 7 new failures from absent endpoints and 51 existing SSO tests passing.
- Field-projection regression failed against inherited browser DTO fields, then passed with explicit CLI DTOs.
- Deployment identity-change regression returned200 before instance binding, then passed after persisted binding checks.
- Final CLI auth/command suite passed24 tests in5.17s.
- Expanded focused run including SSO, architecture, model ownership passed233 tests in8.19s before the last added quotation projection/schema-only tests.
- Subsequent SSO/CLI/service-boundary run passed90 tests in7.81s.
- Real domain tests cover project list/detail visibility, live permission removal, and ordinary quotation context projection.
- Auth tests cover concurrent claim/refresh, consumed-refresh revocation, hash-only persistence, cancel response-loss recovery, CSRF, scope rejection, unknown commands, revisions, rate/poll limits, identity changes, expiry, expired-access logout, presented-grant-only logout and other-employee grant isolation.
- `manage.py check` passed. `makemigrations --check --dry-run` reported no changes.
- `pnpm api-client:generate` passed. `pnpm contracts:check` passed.
- `pnpm verify:static` final rerun passed after typed-error/schema additions (session79630). Ruff lint/format and frontend ESLint both completed successfully.
- `pnpm verify:test-tools` passed69 tests, with dependency deprecation/resource warnings from lark SDK.

The first baseline attempt collided with the parent's concurrent test process and its test database was dropped. That run was discarded and a clean database baseline rerun provided the51 SSO passes above.

## Limitations and follow-up ownership

Full repository backend pytest and remote CI have not been claimed. Parent owns full-suite validation and final integration review. No frontend/CLI implementation is included in this task. Existing browser `can_*` capabilities in quotation output remain domain facts, with `effective_actions:[]` indicating the CLI exposes no mutation actions. Refresh/claim response loss requires cancellation/re-pairing as designed.

## Review fixes after task1 handoff

Confirmed and fixed three review findings.

- Creation rate limits derive a validated client IP from X-Real-IP only when the actual REMOTE_ADDR belongs to an explicitly configured `MMOS_CLI_TRUSTED_PROXY_CIDRS` network. The default allowlist is empty. Malformed forwarded values fall back to the actual peer bucket. Invalid configured CIDRs reject creation. Environment/Compose wiring is included.
- Pairing polling budgets are now keyed to the device after secret verification. Refresh budgets are keyed to the verified credential's grant. Independent devices/grants behind a shared reverse proxy retain independent budgets. Invalid device secrets cannot consume the valid device's budget.
- Django Http404 from real project/quotation domain queries now produces the CLI NOT_FOUND envelope. Browser routes retain Django Ninja's original detail response including its DEBUG behavior.
- Consent DeviceInfo now includes the request's persisted instance_id. Changing the configured deployment identifier does not rewrite the deployment displayed for an existing pairing request.

Fresh TDD evidence used a separate PostgreSQL base database `mmos_cli_fix` and Redis databases3/4/5 while the parent owned the original full-suite database. The initial review regression run produced8 expected failures and28 passes. After the fixes,36 tests passed. After adding default-deny proxy and independent-budget assertions, the expanded CLI+SSO+service-boundary run passed105 tests in11.08s.

Real query regressions cover both nonexistent and out-of-scope IDs for project.get and quotation.context, verify the CLI machine error/correlation ID and verify browser404 compatibility. Proxy regressions cover distinct trusted client addresses, untrusted forged headers, an empty trusted-proxy configuration and malformed X-Real-IP values.

`manage.py check` passed. Migration drift reported no changes. `pnpm api-client:generate` and `pnpm contracts:check` passed. Final `pnpm verify:static` rerun passed Python Ruff lint/format and frontend ESLint under session19505. Generated OpenAPI/API client include the consent deployment field. Full backend suite results remain owned and reported by the parent. The unrelated baseline output-normalization failure was not changed.
