---
name: mmos-payroll
description: Query and maintain MMOS global cost-grade rates and position costs (including CSV/file import and batch preview/apply).
---

Use `mmos-cli schema --domain payroll --list` to inspect all payroll cost-rate and position-cost commands.

## Rules & Workflows

1. **Field-level privacy**: All `PositionCost*` responses carry live `field_access`; masked or invisible cost figures remain `null` and must never be replaced with `0`. Never log cost/salary payloads to external files.
2. **Cost-grade rates**: Read via `payroll.cost-grade-rates.list [--month YYYY-MM]` and update via Session-confirmed `payroll.cost-grade-rates.update` using the exact `expected_version` string and decimal string `daily_rate`.
3. **Position costs batch workflow**:
   - Query current/history costs via `payroll.position-cost.list`, `payroll.position-cost.options`, `payroll.position-cost.summary`, and `payroll.position-cost.changes`.
   - Preview a batch via `payroll.position-cost.batch.preview` to obtain `digest`.
   - Apply via Session-confirmed `operation plan --command-id payroll.position-cost.batch.apply` using the exact `preview_digest`.
   - Retry failed downstream recalculations via `payroll.position-cost.changes.retry`.
4. **Position costs file import**:
   - Upload source file via `payroll.position-cost.import.upload` (`transport="multipart"`, `--file PATH --idempotency-key KEY`) to obtain `archive_id`.
   - Preview or apply CSV content via Session-confirmed `payroll.position-cost.import`.
