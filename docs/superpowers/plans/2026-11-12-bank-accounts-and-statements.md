# Bank Accounts and Statements Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Do not commit, merge, deploy, or write business databases without subsequent user authorization.

**Goal:** Manage company CNY bank accounts, import four bank statements into the existing cash journal, and reconcile account balances without duplicate cash effects.

**Architecture:** annotation owns banks/accounts and bank-import provenance; CashJournalEntry remains the sole cash fact. Separate raw statement rows from posted entries; approval/receivable allocations do not create a second cash fact. Explicit cutover protects legacy total-book history.

**Tech Stack:** React19/TypeScript/Ant Design, Django5.2/Ninja/ORM/PostgreSQL18, existing openpyxl for backend parsing.

**Spec:** docs/superpowers/specs/2026-11-12-bank-accounts-and-statements-design.md

## Global Constraints

- Fixed codex/develop workspace, base9345e480. No main edits, no real bank imports, no live migration.
- Test first, observe relevant failure, implement and verify. Tests use synthetic values preserving bank headers and structural anomalies; never copy customer files into repo.
- Public API wrappers use services.py; finance fields and action permissions are explicit. Raw xlsx via default_storage, no direct TOS SDK.
- Money uses Decimal; account identifiers remain text; no guessed history mapping. No automatic backup cleanup or branch creation.
- Each agent owns the files below; controller integrates shared registration and generated files after services stabilize. No concurrent tests on same database.

## Shared contract

Base `/api/v1/annotation-projects`.
- GET/POST `/banks`, PATCH `/banks/{bank_id}`.
- GET/POST `/bank-accounts`, GET/PATCH `/bank-accounts/{account_id}`. List supports status/search, offset/limit and returns items/count.
- POST `/bank-accounts/{account_id}/opening`, GET `/bank-accounts/{account_id}/opening-history`.
- GET `/bank-balances` date_from/date_to; POST `/bank-balances/activate` with opening_date,version,reason,evidence_reference,idempotency_key.
- GET/POST `/bank-accounts/{account_id}/reconciliations` with as_of_date,actual_balance,reason,evidence_reference,version,idempotency_key.
- POST `/cash-journal/{entry_id}/bank-account` explicit legacy attribution with account_id,version,reason,idempotency_key.
- GET `/bank-transfers/candidates`, POST `/bank-transfers` with outgoing_entry_id,incoming_entry_id,outgoing_version,incoming_version,idempotency_key; pair only posted unallocated equal opposite cash facts. POST `/bank-transfers/{transfer_id}/cancel` with version/reason/key.
- Existing CashEntryCreate, refund, invoice receipt, quotation refund: optional bank_account_id structurally, required once bank mode active. CashEntryOut adds bank_account_id/account label, account balance and transfer/link status. GET cash-journal supports bank_account_id.
- Import POST `/bank-imports/preview` multipart file/account_id/idempotency_key/confirm_account(bool for ICBC source without account); GET `/bank-imports`, GET `/bank-imports/{batch_id}`; POST `/bank-imports/{batch_id}/confirm` body version,idempotency_key,decisions[{row_id,action:POST|MATCH|SKIP,entry_id?,reason?}]; POST `/bank-imports/{batch_id}/cancel` version/idempotency_key/reason; GET `/bank-imports/{batch_id}/source` authorized original-download endpoint (reuse integration response if practical).
- Import preview Out: id,version,status,account_id,bank_name,original_name,format,source_count,income,expense,warnings,rows[{id,row_number,transaction_at,income,expense,bank_balance,counterparty_name,counterparty_account,summary,bank_reference,status,message,candidate_entry_ids,entry_id}],field_access, capabilities. Detail pagination may be added with front/back agreement.
- Core exports `require_bank_action(actor, action)`, `bank_account_for_cash(actor, account_id, business_date, *, inherited_account_id=None)` and `post_bank_import_entry(actor, *, account, transaction_at, income, expense, counterparty_name, summary, transaction_reference, source_key)` via annotation services, plus bank account selector/options with safe financial projection. Core/helper signatures coordinated directly with importer before use.

## Task 1 — Bank accounts, cash integration and balances (core agent)

Files: new models/banking.py, bank_schemas.py, bank_api.py, use_cases/banking/{accounts,balances,access,transfers}.py; new annotation0129 and required iam permission migration; modify cash_journal.py/cash_balance.py and existing cash schemas/services, source writers/read projections; tests/test_bank_accounts.py,test_bank_balances.py,test_bank_cash_integration.py. Own iam permission/catalog changes, bank DTOs and model exports; coordinate import model export with controller.

- [x] Write failures: missing bank/account endpoints; duplicate account; immutable account identity; closing nonzero; unconfirmed opening; cash writes without account after activation; balances derived without old-total double count; legacy attribution explicit; two-leg transfer preserves total and excludes external totals; zero-date/masked-permission cases.
- [x] Implement persisted banks/accounts/opening revisions/activation/reconciliation/transfers and deterministic ordered locking/version/idempotency.
- [x] Integrate all actual-cash writers and balances; imported-unclassified cash can later allocate without duplicate effect. Existing legacy mode remains until explicit activation, never fabricate initial balances.
- [x] Run real PostgreSQL focused tests and Django migration check; report fresh results and helper/DTO contract to other agents. No commits.

## Task 2 — Four adapters and import lifecycle (import agent)

Files: new use_cases/bank_imports/{parsers,service,...}.py, models/bank_imports.py, bank_import_schemas.py, bank_import_api.py, annotation0130(depends0129), tests/test_bank_statement_parsers.py,test_bank_imports.py. Do not edit existing core cash/model-export/catalog files; request controller/core integrations explicitly.

- [x] Synthetic workbooks use headers/date/amount styles from the spec. Assert ICBC repeat voucher survives, BOC own-account direction crosscheck, CMB missing rows warning, foreign account/currency/error rows, decimal exactness, no precision-lost numeric account accepted silently.
- [x] Observe parser RED then implement independent parsing, bounded upload/sheet/row limits, normalized rows and completeness checks; read source fixtures only locally.
- [x] Add DB tests for preview/confirm atomicity/idempotency, source file retention and permission, duplicate IDs conflict vs weak suspect, matching hand-written entries, skip reasons, concurrent revision conflict, irreversible linked cancellation blockers.
- [x] Implement models/migration + services using public cash-entry service, preserve raw lines/file and full provenance; no raw bank values in logs. Newly imported records may post without allocations. Before mode activation only preview allowed; posting on/beyond account opening cutoff.
- [x] Verify isolated DB tests and notify controller for router/services/model exports and generation. No commits.

## Task 3 — Bank management, import UX and cash selectors (frontend agent)

Files: new features/banking/* and API wrapper; modify navigation/routes/permissions mapping, existing operations cash editors/filters/records/balance overview and invoice receipt/quotation-refund editors. Own web-admin + packages/ui only. Controller owns e2e harness/tests and generated client.

- [x] Failing component tests for create bank/account, explicit opening/cutover, unknown vs zero balances, closed account selection, import preview decisions/confirm/error/retry, matching existing cash and immutable source details.
- [x] Implement AntD bank/account list and details, opening/history/reconciliation, explicit cutover, transfer candidates/pairing/cancel. Keep minimum operation text.
- [x] Add four-step import wizard + batch history/details/download/cancel, errors and weak duplicate review decisions. Account selector consistently appears in every actual-cash entry path. Finite permissions and generated API client only.
- [x] Verify Vitest + ESLint/tsc (controller generates after schemas settle); report exact labels for browser tests. No commits.

## Task 4 — Integration, privacy-safe E2E, independent review (controller)

Files: shared router registration/services exports when agents request, API contracts/generated client, tests/e2e bank harness/spec and docs/runbooks/bank-accounts.md. Set up owned disposable PostgreSQL/Redis with separate database namespaces per worker; cleanup secrets/services afterwards.

- [x] Review Task1/2 interfaces (cash posting/permissions/migrations) before connecting; retain unrelated work.
- [x] Export Ninja schema/generate client; add focused end-to-end browser workflow with mocked synthetic bank APIs and real components, then backend integration tests for actual cash effects.
- [x] Run Python static, Django check/drift, relevant backend suite, frontend lint/type/Vitest/build and Playwright. Compare unrelated existing failures against base, do not claim full CI success.
- [x] Independent whole-feature review and fix all actionable findings; document cutover and exact four-bank limitations. Report uncommitted development result, no deployment.
