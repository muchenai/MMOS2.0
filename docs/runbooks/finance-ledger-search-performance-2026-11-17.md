# Finance ledger search and query budget fixes

Base: 579aad1f81628eb3caa1f43d71d473cd61674c66. Isolated detached worktree: D:/work/mmos-ledger-fix-20261117. The fixed development workspace contained concurrent integration work and was not edited.

## TC-FR-LED-06

The capabilities producer omitted invoice field rights. It now includes the real invoice field map using the existing finance authorization context. UI and API continue to require full access to project name/code, customer name and acceptance number for combined search; status filtering still requires status and amount. No administrator bypass or permissive fallback was added.

HTTP capability tests cover ordinary finance and administrator accounts and field revocation. Frontend tests cover search submission, pagination and each required field being revoked. Internal browser synthetic acceptance verified customer, project code, acceptance number, and unmatched searches; no business data was read or changed.

## TC-FR-PERF-02

- Per-page CompanyReadFacts replaces per-row historical attribution queries, including negative results. Direct request companies are joined. Default detail/write callers retain their existing behavior; historical invoice snapshot precedence is unchanged.
- FinanceProjection loads batch project/owner information together, avoiding a redundant project lookup for already known projects.
- Domain-denied actions immediately remain false; field rights can only restrict an allowed action, so no unnecessary secondary cash/bank authorization is evaluated for a false receipt action.
- No global/user-attached or cross-request cache was introduced. Same-actor permission, deny, login and account revocations remain covered.

Measured 1-row -> 5-row SQL counts, same isolated PostgreSQL tests:

| List | Mode | Before | After |
| --- | --- | --- | --- |
| Billing requests | LEGACY | 31 -> 35 | 30 -> 30 |
| Billing requests | GRANULAR | 41 -> 45 | 40 -> 40 |
| Historical invoices | LEGACY | 46 -> 50 | 29 -> 29 |
| Historical invoices | GRANULAR | 41 -> 45 | 39 -> 39 |
| Receipts | LEGACY | 29 -> 29 | 29 -> 29 |
| Receipts | GRANULAR | 39 -> 39 | 39 -> 39 |

Both posted and reversed allocation cases meet the original growth <=2 and total <=40 assertions. The budget remains unchanged. Additional tests cover five distinct projects and direct, reviewed historical, and missing company attribution. These figures describe the specified unfiltered list budget, not a universal bound for every searched/detail request. No response-time percentage claim is made.

## Validation and limits

- 61 backend capability/performance/authorization tests passed.
- 24 frontend tests passed.
- Expanded backend regression: 71 passed, 4 failed. All four failures reproduce on archived unmodified base 579aad1f in the same test environment: test_finance_work_items_project_nested_values_and_hide_tax_originals; test_customer_create_only_uses_capability_field_metadata_without_list_access; test_cash_history_actor_has_registered_permission; test_stale_application_is_needs_info_before_pagination. No full-suite pass is claimed.
- pnpm verify:static, TypeScript, Django check and migration drift passed.
- OpenAPI/client regenerated: no differences, no migration needed.
- Logs under scratch/: baseline.log, optimized-final.log, frontend.log, regressions.log, baseline-regressions.log, static.log, types.log.
- No commit, merge, push, deployment or live data repair performed.
