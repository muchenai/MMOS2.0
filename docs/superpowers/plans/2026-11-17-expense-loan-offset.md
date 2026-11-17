# Expense loan offset Implementation Plan
> Use subagent-driven-development; write behavior tests before implementation.
**Goal:** Deliver approved noncash expense/loan settlement.
**Spec:** ../specs/2026-11-17-expense-loan-offset.md
**Architecture:** annotation owns audited offset+reversal facts linked to integration approvals and real cash allocations. integration owns trusted approval identity and exposes read contract. Existing journal remains sole cash facts. Shared CashBook lock serializes offset with cash operations before approval row locks.
## Constraints
React19/AntDesign; Django5.2/Ninja/Pytest/Postgres18. No cross-module model writes, no old migration edits. Preserve unrelated files. No commit/merge/deploy. Final generated client mandatory. Browser IAB only.
## Task1 Domain/API
- [x] Model/migration positive amounts, original loan allocation, expense approval, owner/company/currency snapshot, actor/idempotency/reversal audit. Add API schema/routes/services.
- [x] Failing tests multiple loans, exact/partial/full, duplicate request, over-allocation, cross-person/company/currency, no actual disbursement, rejected approval, no cash change, revoke restores, permission denied.
- [x] Implement locking and source-identity read checks, fixed decimal handling; freeze source versions; never infer name.
## Task2 Integration and cash guards
- [x] Expose reliable source applicant identity if missing through integration adapter only. Coordinate domain interface early.
- [x] Payment/repayment/return/correction guards subtract offset and serialize with command; settlement projection separate offset from actual paid; source refresh revalidates reductions/conflicts.
- [x] Failing tests existing payment/refund paths cannot overdraw reserved capacity; readonly projection scoped.
## Task3 Frontend
- [x] Detail panel shows separate financial numbers and offset history; multi-loan modal, confirmation/reversal with reason, existing permissions.
- [x] Tests readonly/forbidden, amount caps, server conflict, success reload, no fake cash record.
## Task4 Validation
- [x] Generate API, static/type/Vitest/backend Pytest/check/migration drift; isolated disposable DB; inspect browser if possible. Review spec+quality, resolve issues.

## Verification 2026-11-17
- New domain/HTTP/concurrency plus payment/cash correction tests: 77 passed. Frontend finance approvals and offset: 66 passed.
- verify:static, typecheck, contracts:check passed. manage.py check and makemigrations --check --dry-run passed. Full migration graph executed in disposable PostgreSQL18, integration0042 and annotation0135 included. Production migrations NOT run.
- Expanded backend run:176 passed,5 failed. Clean untouched main reproduced all5: attachment source_reference legacy assertions(4) and missing permission conversion operations(1). Agent additional source-field assertion failure also reproduced on clean main: receipt.reason editable metadata (1). These 6 known failures are not claimed passing.
- Review P1 fixed and regression red/green: original expense100 paid100 refund50 then offset50 cannot void refund to restore paid100 while offset50 remains. Guard predicts restored settlement under same ledger lock.
- IAB synthetic component harness verified offset1000 on expense1200 -> cash paid0, offset1000, outstanding200; reversal returns offset0,outstanding1200 with retained reason/history. No real source synchronization, employee payment or finance data mutation performed.
- Source applicant identity is vendor open_id (confirmed official installed SDK field), user confirmed initiator is actual employee. Legacy approvals require successful re-read before offset; no name fallback.
- No commits/merge/push/deploy. Fixed develop updated to f67ac7a5 at start; unrelated 2026-11-10 deployment plan preserved.
