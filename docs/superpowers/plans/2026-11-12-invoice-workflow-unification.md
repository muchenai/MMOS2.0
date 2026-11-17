# Invoice workflow unification implementation plan

> Use subagent-driven-development and test-driven-development; implementation is already authorized. Do not commit, merge, push, deploy, or edit business data.

**Goal:** PMO acceptance review has one todo entry point; finance has one complete invoice matter list and invoice history.

**Architecture:** Preserve acceptance and billing models and existing workflow transitions. Add a server-side read projection of applications and legacy requests/groups before pagination. Reuse canonical detail routes and finance field permissions. Preserve PMO instruction preparation and current closure policy.

**Tech stack:** Django/Ninja/ORM, React/TypeScript/Ant Design.

**Spec:** User-approved requirements provided in the parent task, reproduced below.

## Global constraints

- PMO acceptance reviews use assigned todos; financial-only roles cannot approve acceptance via API or UI. Existing routing and scope remain authoritative.
- Finance ledger has exactly 开票事项 (default) and 历史开票 (normal/reversed actual invoices).
- All old/new invoice work remains reachable; aggregate before pagination/search/status. Exclude duplicate reserved batches without hiding their applications.
- Keep PMO 安排开票, including single/multiple batches; it is preparation, not another approval.
- 反馈开票问题 only returns invoice work to PMO, never acceptance or project status.
- Preserve legacy links, partial invoicing, zero completion, receipts, evidence permission, and current project closure policy; do not migrate historical records automatically.
- Only current isolated worktree is editable. Main and develop are untouched. No commit, merge, push, deployment, or business data writes.

## Task 1: Backend projection and acceptance boundary

Owned files: apps/erp-server, contracts/openapi, packages/api-client generated schema.

- [x] Inspect acceptance permissions, todo route resolution, billing reservations, groups, and financial projection.
- [x] Write failing tests for finance-only review rejection, PMO assignment scope, complete mixed-source pagination/search/status/reservations, and feedback preserving acceptance.
- [x] Add unified invoice-matter API with stable source identity, existing canonical detail route, truthful normalized status and field-access projection.
- [x] Return canonical acceptance review todo ID for frontend navigation, reject financial-only approval in the shared service.
- [x] Run targeted pytest, Ruff, Django checks, migration drift and generate schema/client.
- [x] Report exact interface, validation and limitations.

## Task 2: Frontend canonical entry points

Owned files: apps/web-admin; consumes Task 1 generated API without editing backend or generated schema.

- [x] Write failing interaction tests for two tabs, unified matter links, URL compatibility, todo navigation and feedback terminology.
- [x] Replace parallel invoice work lists with the server paginated unified projection.
- [x] Navigate acceptance detail/project review actions to assigned todo; preserve detail evidence and todo-only review controls.
- [x] Reuse existing invoice detail actions, label feedback with invoice-only semantics, and preserve PMO arrange step.
- [x] Run scoped Vitest, ESLint, TypeScript and critical synthetic browser flow.

## Task 3: Integration and independent review

- [x] Review complete diff against constraints and test evidence.
- [x] Resolve findings and rerun affected checks.
- [x] Record decisions, status mappings, compatibility and final verification limitations.

## Decision inventory

- Reuse RETURNED for invoice feedback where existing transition only changes BillingApplication. Labels communicate invoice issues, not acceptance rejection.
- Historical V1 acceptance routes stay separate unless safely routed by an existing todo; no automatic data migration.
- Normalize workflow status from source truth rather than substituting labels for unrelated underlying states. Keep inactive history explicit if needed.
- Field search/status gating follows existing finance permissions, including hidden/masked fields.
- This task does not change the current project closure, invoice reversal, or receipt behavior.
