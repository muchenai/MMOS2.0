# Quotation Amendments Implementation Plan

> **For agentic workers:** Use subagent-driven-development for the two implementation tasks, then integration verification. The user has authorized execution; no further execution-choice prompt is needed.

**Goal:** Implement permission-controlled approved quotation edits, PM review, PMO direct application, and auditable historical amount corrections.

**Architecture:** Annotation owns amendment proposals, effective values, and financial adjustment records. Approval owns fixed single-node tasks and immutable decisions. IAM evaluates explicit new permissions and existing project scope. Keep current quote ID and frozen approval snapshots while recording each effective revision.

**Tech Stack:** React 19, TypeScript, Ant Design, Python 3.13, Django 5.2, Ninja, PostgreSQL 18.

**Spec:** `docs/superpowers/specs/2026-10-15-quotation-amendments-design.md`

## Global Constraints

- Read AGENTS.md. Runtime modules remain annotation/approval/iam etc.; cross-module writes use services.
- Existing real invoice, receivable and receipt facts remain intact; historical corrections are explicit and audited.
- PM proposals do not take effect until approved by another authorized user; PMO direct permission applies immediately.
- New permissions are explicit grants, never inferred from a department display name or old broad permissions.
- Only isolated test databases; no production migration, grants, external communications, pushes or main merges.
- No new frontend/backend libraries. Changes to routes/DTOs require OpenAPI/client regeneration.
- Keep original price strings and six decimal places; historical amounts use two decimal places.

## Task 1: Backend amendment, history and adjustment workflow

**Files:**
- Create `apps/erp-server/src/modules/annotation/models/quotation_amendments.py` and export from models/__init__.py; additive migration.
- Create `quotation_amendment_schemas.py`, `quotation_amendment_api.py`, `use_cases/quotation_amendments.py`, `use_cases/quotation_amendment_queries.py`, `use_cases/quotation_adjustments.py` under annotation; expose via services and API registration.
- Modify IAM permission_catalog.py and registration migration; legacy permission mapping only to recognize new exact grants, no automatic grant from coarse permissions.
- Modify approval fixed business_tasks/todos schemas and dispatch for `PROJECT_QUOTATION_AMENDMENT`, via annotation services.
- Modify quotation_queries capabilities as additive fields with defaults and preserve old quote routes; adjustment-aware acceptance/billing summary and project-close checks.
- Test `apps/erp-server/tests/test_quotation_amendments.py`, `test_quotation_adjustments.py`, permission/approval integration and migration tests.

**Interfaces:** Under `/api/v1/annotation-projects`, design typed endpoints for project amendment context, impact preview, submit/direct-apply, detail/list, review/withdraw, adjustment listing and actual-resolution registration. Prefix `quotation-amendments` / `quotation-adjustments`; use current version, idempotency key and preview fingerprint. Report exact schema names and API paths to controller for Task 2; generate contract before handoff. Public services accept `(actor, ...ids, data)` and queries accept bounded offset/limit.

- [ ] Write focused integration tests before implementation. Key expectations:
  ```python
  assert submit_as_pm().status_code == 200
  assert quote.unit_price == old_price  # refresh from DB first
  assert review_as_same_pm().status_code == 403
  assert approve_as_reviewer().status_code == 200
  assert approved_snapshot == original_snapshot
  assert original_invoice.amount == issued_amount
  assert original_receipt.amount == actual_received
  ```
- [ ] Run red tests against isolated PostgreSQL; record the missing behavior.
- [ ] Implement minimal model/permission/command/query flow following spec, with explicit lock order structure→project→quote/amendment→batches/financial records. Branch on draft vs approved/history states rather than invoking old quotation eligibility or project transitions.
- [ ] Implement history impact preview and apply with immutable before/after snapshots. Validate all selected rows before applying any; zero, duplicates, foreign project IDs, outdated fingerprints must be handled explicitly.
- [ ] Implement pending difference processing with auditable evidence and accurate financial current-target projection. Resolve repeated amendments and negative differences without double-counting. Original facts cannot be silently overwritten, real refunds/credits cannot be claimed from merely opening/approving an amendment.
- [ ] Integrate new approval type, scopes, self-review rejection, withdrawal, concurrent direct edits and terminal project guards. Validate permissions on each read/write and upload references against original project and purpose.
- [ ] Run focused quotation/amendment/acceptance/settlement/permissions tests and Ruff/check/migration drift. Export OpenAPI then run `pnpm api-client:generate` with isolated DB config.
- [ ] Record exact APIs, test evidence and any unresolved edge cases in task report; create local checkpoint commit restricted to backend/contracts/generated client.

## Task 2: Frontend edit, review and difference handling

**Files:**
- Create `apps/web-admin/src/features/quotations/QuotationAmendmentPage.tsx`, `QuotationAmendmentReview.tsx`, `QuotationAdjustmentPanel.tsx`, focused tests and API adapters using generated client.
- Modify quotation detail/entry/list routing, project quotation entry, app router/breadcrumbs and TodoPage for new review type. Reuse shared field controls and reading UI.
- Extend permission labels/catalog integration only where backend catalog is not already the source.
- Create `tests/e2e/specs/quotation-amendments.spec.ts` using isolated fixtures and runtime screenshots; integrate real backend flow where runner supports it.

**Interfaces:** Consume Task 1 generated DTOs and capabilities; do not handwrite competing API schemas. Use context before mutation. Every payload carries the preview fingerprint/version/idempotency provided in Task 1; fail closed when permissions change.

- [ ] Read Task 1 report and generated schema. Write tests for PM proposal, PMO direct action, preview invalidation after any field/history selection change, read-only permission loss, and immutable displayed originals.
- [ ] Add edit entry only for backend-authorized approved quotes. Provide current-vs-proposed view and required reason; historic batches page server-side with no lost selection IDs.
- [ ] Render impact preview including old/new/delta, issued and paid facts; surface conflicts without losing entered data. Pending proposals continue showing old effective quote.
- [ ] Add amendment review to todos with before/after and history impact; reject self-review via server and UI capabilities. Add withdrawal for owners.
- [ ] Show financial differences and typed evidence-based resolution form only with explicit permission. Preserve existing invoice/receipt navigation and actions.
- [ ] Run focused Vitest, ESLint, TypeScript, build; Playwright desktop/mobile approval/edit/difference paths, no horizontal overflow or mocked production sessions.
- [ ] Record screenshots/tests/report; local checkpoint commit limited to frontend/E2E.

## Task 3: Integration and delivery

- [ ] Review task diffs for spec and quality; resolve load-bearing findings with scoped tests.
- [ ] Run backend full suite once on frozen sources in a uniquely owned PostgreSQL test DB, all frontend tests, generated-contract consistency, migration drift and Django check.
- [ ] Run real isolated API flows: approved quote→PM proposal→review and PMO direct apply; historical draft/accepted/invoiced/paid adjustments; stale previews; permissions revoked after preview; repeated requests; outstanding adjustments block closure.
- [ ] Inspect browser screenshot and record exact verification. Document migration/authorization and adjustment workflow in runbook.
- [ ] Report finished behavior and any limitations; leave main, business database and real authorizations unchanged until separately requested.
