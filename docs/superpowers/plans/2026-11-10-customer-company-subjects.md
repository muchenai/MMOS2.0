# Customer company subjects implementation plan

> **For agentic workers:** Use subagent-driven-development for task implementation and review. Tasks execute in dependency order; do not deploy, merge or push.

**Goal:** Implement MMOS 2.7.1 unified customers with multiple legal company subjects throughout contacts, applications, projects, acceptance and finance.

**Architecture:** Retain the existing `Customer` ID as the unified business customer to avoid rewriting project identifiers and historical foreign keys. Add `CustomerCompany` as the canonical legal subject and explicit nullable company associations; existing customer finance columns become historical source data only. Reviewed migration can preserve an old customer ID/code as the corresponding company's ID/code without inventing a company for an ambiguous record. Existing immutable application and invoice snapshots remain immutable.

**Tech Stack:** React 19, TypeScript, Ant Design, Django 5.2, Ninja, PostgreSQL 18, Celery; no new dependencies.

**Spec:** `docs/superpowers/specs/2026-11-10-customer-company-subjects.md`; source Feishu document BF6Bd1RL0olDBrxXguLcjGb6nWb revision 14. Full working source is preserved in the ignored execution workspace as spec.md.

## Global Constraints

- Keep existing project, application, contact, acceptance, invoice IDs and money.
- No name matching for historical company mapping; unresolved records remain unresolved with reasons.
- Permissions are capabilities and data scopes, never department-name checks; project company correction is a separate capability.
- Subject inactive only restricts new invoicing. Contacts, applications, visits and acceptance remain available.
- ByteDance signing follows stable Customer.requires_quotation_signing, never name matching.
- Reuse trial output binding; startup creates missing management todo and existing output repair only when actually absent.
- All mutations have transaction, version/idempotency and audit boundaries. No live migration/data writes in this development task.
- Parent generates additive migrations and API contracts after models/routes converge. Tests use isolated services only.

### Task 1: Customer and company foundation

**Files:** models/partners.py; new company schemas/API/use_cases; use_cases/catalog.py; annotation/services.py and api.py registration; tests/test_customer_companies.py.
**Interfaces:** `CustomerCompany(company_id, company_code, customer, short_name, full_name, taxpayer_id, invoice_project_name, tax_classification_code, payment_terms_days, status, version, created_at, updated_at)`. `company_for_customer(customer_id, company_id, *, lock=False)` validates identity/membership without rejecting inactive. `company_snapshot(company)` returns identity and legal/billing snapshot. Subject APIs use `/customer-companies`, `/customer-company-options`; keep basic options separate from complete financial DTOs. Subject operations reuse customer maintenance capabilities and field authorization, but changing a project's company gets `annotation.change_project_company`.
- [x] Add failing tests: customer can be saved by name alone; two companies share customer; normalized tax globally unique including inactive; subject name collision warning; idempotent create; stale version; inactive terminal; referenced delete/reparent denied; basic DTO excludes tax/finance.
- [x] Implement model and service with raw taxpayer text and database `Upper(Trim(taxpayer_id))` uniqueness. Generate subject codes using a locked sequence, never reuse used codes.
- [x] Separate customer name/signing policy edits from subject finance edits; reject new writes to legacy customer financial columns with actionable instructions.
- [x] Add strict DTOs/routes/service exports and capability registration. Subject selectors require existing authorized application/project or relevant customer permission.
- [x] Run focused tests and static checks; document exact evidence.

### Task 2: Contacts, visits, applications and project associations

**Files:** models/customer_contacts.py; models/projects.py; customer_contacts_schemas.py; customer_contacts_api.py; use_cases/customer_contacts.py; application and subproject field/propagation paths; project company correction use case/API; related tests.
**Interfaces:** nullable `Project.company` and `CustomerContact.company`; new contacts require company. Application snapshots carry `company_id` and `company_snapshot`. Project customer information returns company identity and `can_change_company`. `change_project_company(actor, project_id, {company_id, version, reason})` accepts only same-customer subject, enforces dedicated scope, and atomically clears incompatible roles/history.
- [x] Add failing tests for company-scoped contact uniqueness, cross-company same name, inactive contact maintenance, source snapshots on visits, role clear/multi-role, no subject/no roles, all three application paths.
- [x] Enforce company membership everywhere snapshots are validated and applied. Preserve saved names/IDs; don't overwrite later manual project updates on retry.
- [x] Separate narrow correction action from ordinary PM/PMO project edits. Any non-void acceptance or invoice blocks correction with actual record identifiers; immutable accepted facts never rewritten. Void/withdraw/reversal evidence must actually exist, not a boolean supplied by caller.
- [x] Extend contact reference protection to company changes and retain current/historical visibility rules and visit privacy.
- [x] Verify scoped API tests including direct forged payloads.

### Task 3: Signing and startup

**Files:** use_cases/project_startup.py; project_signing_management.py; signing/startup tests.
- [x] Reproduce WAITING_START project with valid quote and links but unconfirmed required signing; assert it cannot start.
- [x] Add signing to authoritative startup predicate and re-evaluate after signing saves. No duplicate link todos, no reactivation of paused/closed projects.
- [x] Verify non-signing customer and company-null cases, company rename/new-company inheritance, final source save triggers startup exactly once.

### Task 4: Acceptance and finance subject boundary

**Files:** models/acceptance.py; acceptance_groups.py; billing_requests.py; customer_finance_sync.py; settlement model; acceptance, group invoice and finance sync use cases/DTOs/tests.
**Interfaces:** nullable historical `company` and immutable `company_snapshot` on AcceptanceBatch/AcceptanceApprovalGroup/AcceptanceBillingRequest/Invoice. New acceptance requires project company; approval rechecks snapshot identity. Company finance jobs key by company/version/target; never fall back to unified customer's old finance data for new business.
- [x] Failing tests for empty company at every creation/submit path and mixed-company group denial; same-company cross-project mixed stage/final success.
- [x] Freeze company on acceptance and approval; keep group/member IDs, one financial task and invoice idempotency; historical unresolved groups block new handoff/invoice instead of guessing.
- [x] Source invoice data from subject; inactive blocks creating new invoices, not completing already-created invoice workflows.
- [x] Scope company finance propagation to matching subject pending records. Recheck version/status under locks; issued snapshots remain unchanged. Recalculate only unpaid/partpaid due dates, preserve paid; null terms stays null.
- [x] Verify amount allocation, retry after response loss, failed handoff, and two subjects with different terms.

### Task 5: Frontend and API contracts

**Files:** apps/web-admin/src/features/projects customer/contact/application/project/acceptance/finance components; generated contracts/openapi and packages/api-client; focused Vitest/Playwright tests.
- [x] Generate API client from converged backend.
- [x] Customer list/detail shows business customer + company table. Company editor contains required name/full-name/tax and optional invoice fields. Keep basic/financial views permission-safe.
- [x] Contacts select company, applications cascade customer/company/three role arrays with explicit clear on company change; no implicit selection.
- [x] Project company correction is independent from role edit; read-only for PM/PMO; show blockers and evidence. Visits expose company snapshot only with visit permission.
- [x] Acceptance candidates show company and prevent mixed-company selection; retain backend enforcement. Finance detail displays subject identity/status/snapshot.
- [x] Run interaction tests, TS/ESLint/build and responsive checks without writing real business data.

### Task 6: Historical preflight and reviewed mapping

**Files:** new customer_company_preflight management command; company reconciliation models/use case/command/tests; docs runbook.
- [x] Read-only inventory captures source IDs, versions, digests, references and monetary/count baseline with explicit unresolved reasons.
- [x] Reviewed mappings require target identity, evidence and actor permission. Compare current source digest/version before each write; process independently with idempotent result logs.
- [x] Preserve source ID/code/created_at when explicitly verified one company. Duplicate normalized tax requires canonical mapping; never split same-name contacts automatically.
- [x] Reuse normal correction rules for already-effective relationships; never mutate approval/invoice immutable snapshots. Resume completed records and report conflicts instead of overwriting.
- [x] Test repeated execution, interrupted batch, concurrent changes, unresolved mixed groups and invariant counts/amounts.

### Task 7: Integrated review and delivery

- [x] Additive migrations; `manage.py check`, migration drift check, Ruff, targeted backend integration, generated contract check, ESLint/TS/Vitest/build.
- [x] Review source against document sections 4–12, with explicit historical unresolved/data-upgrade boundaries.
- [x] Record files, tests, pending deployment steps; keep feature branch for user review. No automatic live migration, commit/merge/push, or service restarts.

Implementation and scoped final review completed. Local results and deployment boundaries: [delivery report](../../2026-11-10-customer-company-delivery.md). Development evidence was recorded before commit/merge; subsequent local integration is recorded in the delivery report. No deployment executed.
