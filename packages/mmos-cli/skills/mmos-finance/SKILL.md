---
name: mmos-finance
description: Operate MMOS billing applications, cash journal, bank accounts, bank transfers, bank statement imports, and expense loan offsets.
---

Use `mmos-cli schema --domain settlement --list` to inspect all finance, billing-application, cash, banking, and loan-offset commands. Use `mmos-cli finance +overview [--date-from YYYY-MM-DD] [--date-to YYYY-MM-DD]` for a partial-resilient summary across cash overview, journal pending review summary, bank balances, invoice/receivable summaries, and invoice matters.

## Rules & Invariants

1. **Strict decimal strings for money**: Every amount (`income`, `expense`, `amount`, `opening_amount`, `actual_balance`, `quantity`, `unit_price`, `tax_rate`) must be passed as a decimal string (e.g., `"1200.50"`), never as a binary floating-point number. Invisible financial fields remain `null` and carry `field_access`; never replace `null` with `0`.
2. **PMO vs Finance billing applications**:
   - PMO uses `billing-application.candidates`, `billing-application.create`, `billing-application.list/get`, and `billing-application.cancel`.
   - Finance uses `finance.invoice-matters.list`, `finance.billing-application.list/get/companies`, and ERP Session-confirmed `finance.billing-application.confirm-company`, `finance.billing-application.return`, `finance.billing-application.complete-zero`, and `billing-application.invoice.create`.
3. **Bank statement import flow**:
   - Upload & parse an `.xlsx` statement via `bank-import.preview` (`transport="multipart"`, requires `--account-id`, `--file`, `--idempotency-key`).
   - Inspect parsed rows via `bank-import.get --batch-id ID` and download original files via `bank-import.source.download --batch-id ID --output PATH`.
   - Confirm row decisions (`POST`/`MATCH`/`SKIP`) via Session-confirmed `operation plan --command-id bank-import.confirm` or cancel via `bank-import.cancel`.
4. **All fund-moving mutations require ERP Session confirmation** (`confirmation_mode="session"`): `billing-application.invoice.create`, `bank-account.update`, `bank-account.opening`, `bank-account.reconciliations.create`, `cash-journal.bank-account.assign`, `bank-transfer.*`, `bank-import.confirm/cancel`, `cash-journal.create/allocations.append/allocation.change/allocation.unlink/refund/correct/review.confirm`, and `expense-loan-offset.create/reverse`. Always run `operation plan` -> review in ERP Session -> `operation execute --id UUID --idempotency-key KEY`.
5. **Retired legacy endpoints (`availability="not_enabled"`)**: `cash-balance.opening.preview/confirm`, `cash-balance.reconciliations.create`, `cash-journal.update`, and `cash-journal.void` are retired. Follow their `reason` guidance to use `bank-account.opening`, `bank-account.reconciliations.create`, and `cash-journal.correct`.
