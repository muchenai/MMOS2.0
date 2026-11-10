# Company total balance implementation plan

> For agentic workers: use subagent-driven-development, one implementation worker at a time, task review and final review. Do not commit or deploy without a subsequent user instruction.

**Goal:** One authoritative company CNY balance built on existing cash journal with reviewed opening, actual cash operations and reconciliation.

**Architecture:** Extend CashJournalEntry with explicit balance inclusion/provenance; singleton cash book and append-only opening/reconciliation/correction history in annotation. No redundant second cash ledger. Existing invoice/approval projections remain derived links.

**Tech stack:** Existing Django/Ninja/ORM/PostgreSQL, React/TypeScript/Ant Design; no new dependencies.

**Spec:** docs/superpowers/specs/2026-11-10-company-total-balance.md

## Global constraints

One company total only. CNY two decimals. Never count approval, operating cost or receipt projection as separate cash. No live data, grant, commit, merge, push or deployment. Independent field-aware authorization, typed generated client, append-only evidence, current version and idempotency required.

### Task 1 — Cash book, opening and balance foundation

Files: new annotation models/cash_balance.py, use_cases/operations/cash_balance.py, cash_balance_schemas.py/API; existing cash_journal model, cash schemas/commands/queries, IAM catalogs and projection helpers, audit/services, migration0122; tests/test_company_cash_balance.py.

Interfaces: public cash_balance(actor,date_from,date_to); preview_cash_opening(actor,data); confirm_cash_opening(actor,data). GET cash-balance and POST cash-balance/opening/preview, /confirm. Returns field_access, version, opening date/amount, current_balance, period opening/income/expense/closing, readiness/pending count and capabilities. Opening preview returns signed preview token bound to proposed values, ledger state and actor; confirmation rejects stale token. Cash entry result adds inclusion state, before/after balance and recorded actor.

- [x] RED: no opening returns null; opening1000+200-50=1150; per-payer filtered rows retain global balances; crossing dates and pending legacy rows prevent false exact totals; actor permissions and row count query ceiling.
- [x] Add models/migration with old rows PENDING_REVIEW, new normal writes explicitly POSTED. No auto population of money or grant.
- [x] Implement locked idempotent preview/confirm with revision evidence; posting query locks consistent with existing structure lock. Gate derived fields via finance field metadata and explicit company balance permission.
- [x] Integrate actual cash creation and read projections; no per-row full-ledger queries. Preserve pre-opening historical query semantics.
- [x] Run targeted old cash + new balance tests, Ruff/check/drift; provide stable DTO and interface handoff, independent review.

### Task 2 — Complete actual cash entry, refund/correction and history reconciliation

Files: operations cash_commands, cash_business_links, invoice_receipts; new cash_adjustments.py; cash balance models/API/schemas as needed; integration finance_payment_targets via public services; tests/test_cash_adjustments.py and source integration tests.

Interfaces: journal create accepts explicit purpose/evidence/reference and optional business association for miscellaneous facts; atomic correct/void, real refund, review legacy inclusion, and balance reconciliation public commands and route DTOs. Share Task1 book revision/lock hooks.

- [x] RED: actual miscellaneous income/expense without invoice; repeated source reference; partial refunds cannot exceed original; cross-project permission denial; linked correction updates receipts/payments without doubling cash; unreviewed legacy cannot mutate projections; reconciliation records delta without cash write.
- [x] Reuse source payment constraints. Fill actual project-payment gap without modifying existing computed cost. Support cash loan repayment/refund with explicit original references; no fake cash for noncash offset or internal transfer.
- [x] Original cash identity/money preserved; reverse erroneous factual effect and dependent receipt allocation atomically, replacement guarded/idempotent. Required related operation permissions; prevent reversing confirmed financial facts indirectly.
- [x] Provide history-review preview/confirm digest and inclusion/exclusion evidence; no auto dedup. Reconciliation snapshot includes book revision and becomes stale on later effect changes.
- [x] Run meaningful concurrency/rollback/source flow regressions and independent review.

### Task 3 — Frontend integration and complete verification

Files: operations/CashOverview, CashJournalPage, CashRecords, CashJournalEditor and API; new CashBalancePanel and dialogs; finance fieldKeys/permissions; generated OpenAPI/client; targeted Vitest and mocked Playwright.

- [x] RED component tests: opening preview then confirm, stale preview preserves inputs, balance hidden without access, miscellaneous submission, correction/refund/review evidence, date range/current balance independence.
- [x] Display global current + selected period opening/in/out/closing, balance trend, detail before/after and actor. Show missing opening/pending review concisely; zero is not missing.
- [x] Reuse existing detail/page conventions and responsive tables. Add actual entry vs existing association, clear refund/correction distinction, opening/reconciliation/history interfaces with guarded buttons.
- [x] Regenerate client, run static/type/build and affected Vitest; browser desktop and390px flows. Integrated backend includes fresh full migration graph and source money invariants.
- [x] Final whole-branch review; document exact evidence, unapplied business migration and manual opening/history tasks. Preserve worktree for user's next commit request.
