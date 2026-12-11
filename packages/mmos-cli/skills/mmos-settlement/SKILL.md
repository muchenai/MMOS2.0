---
name: mmos-settlement
description: Read MMOS invoices, receipts, receivables and billing requests.
---

Use settlement invoices/receipts/receivables/billing-requests and settlement summary --project-id. Use receivables --outstanding-only to request the server projection. Financially invisible fields remain null. Never convert them to zero or recompute money using binary floating point. File download requires an exact file ID and --output local-path. Server filenames never choose local paths. Existing output files require explicit --overwrite.

Start with `mmos-cli schema` and `mmos-cli schema ID`, then query before deciding. Use exact IDs from responses. Do not guess business fields, enum values, required versions or missing records. Stop on version/state conflict and re-read. For registered M2 writes, use an explicit idempotency key and query `mmos-cli operation result --command-id ID --idempotency-key KEY` after uncertainty. NOT_OBSERVED does not prove no execution. An explicit resend must preserve the identical request and key. Never generate a replacement key automatically. Follow server-required ERP Session confirmation for sensitive actions. Login defaults to read scopes. Request write or submit scopes explicitly with `auth login --scopes requirement:read,requirement:write` and review them in the ERP Session.

Delegation covers every object currently visible to the employee for each granted operation. Permissions and object scope are rechecked on every call. Handle 403 without widening scopes automatically. Inspect pagination has_more, truncated, pages_read and next_offset. `--page-all --max-pages 10` remains bounded. Exit 12 carries usable partial or truncated results.


For Session-confirmed operations, run `mmos-cli operation plan --command-id ID --data @payload.json` (exit 10), then `mmos-cli operation get --id UUID`. Review the server-provided impact and confirmation_url in the ERP Session, confirm explicitly, and run `mmos-cli operation execute --id UUID --idempotency-key KEY`. Session confirmation does not prove a human is present. There is no `--yes` bypass. Confirmation only marks the plan confirmed. Execution is a separate explicit request. The default TTL is five minutes and confirmation does not extend it.

Preserve the original command ID, plan ID and idempotency key after `EXECUTION_OUTCOME_UNKNOWN` (exit 6). Query `mmos-cli operation result --command-id ID --idempotency-key KEY` directly, including after the plan is expired or consumed, or after reauthorizing with a replacement grant. NOT_OBSERVED does not prove no execution. Only explicitly resend the original plan/request and key. Never automatically retry or replace the key. Do not save credentials or business payloads in recovery files. Read schema availability, reason_code, Chinese reason and each independent scope. Handle not_enabled without execution. Request necessary scopes explicitly.

Use decimal strings for every amount. settlement.invoice.register-receipt sets cumulative_amount on an invoice. settlement.income.create records actual income and settlement.income.allocate adds allocations using cash_entry_id. Preserve these field and ID meanings. invoice.reverse rechecks all related projects. Income creation and invoice receipt registration require a valid bank_account_id. Income creation accepts paired transaction_reference and reference_scope. Field access is rechecked for previews, execution and receipts.

`settlement.invoice.create`、`settlement.group-invoice.create`、`settlement.billing-request.complete-zero` 和 `settlement.group.complete-zero` 均返回 `BILLING_APPLICATION_REQUIRED`。先核对已有申请的 ID、状态和版本，仅在缺少申请时用 `billing-application.create` 提交。正金额由财务确认客户公司后用 `billing-application.invoice.create` 登记发票。零金额申请用 `finance.billing-application.complete-zero` 办结。用 `mmos-cli schema --domain settlement --replacements` 查看这些入口的参数和权限。

settlement.receipt.create/allocate are not_enabled legacy operations. Read their replacement guidance. settlement.receipt.reverse and settlement.allocation.reverse have no enabled domain capability. For full cash journal, banking, bank imports, and expense loan offsets, read the `mmos-finance` skill.
