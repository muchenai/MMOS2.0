# Configurable Project Approval Implementation Plan

> For agentic workers: use subagent-driven-development task by task, with scoped review after each implementation and whole-branch review at the end.

**Goal:** Implement the user-approved fixed-step configurable initiation approval pool without broadening project access or coupling review to bypass.

**Architecture:** IAM owns operation authorization and assigned-range interpretation. Approval owns versioned policy, candidate snapshots and reassignment. Annotation owns initiation submission, review and business transitions through existing services.

**Tech Stack:** React19/TypeScript/Vite/Ant Design; Python3.13/Django5.2/Ninja/PostgreSQL18; Pytest/Vitest/Playwright.

**Spec:** `docs/superpowers/specs/2026-10-20-configurable-approval-routing.md`.

## Global Constraints

- Work only in isolated worktree `codex/configurable-approval-routing`, baseline `5b85276fe9af8b01c52366c31e4b254d9ea2c77a`.
- Do not change live main checkout, real permissions or runtime databases. Use unique disposable test databases.
- Do not rewrite existing migrations. All cross-module mutation passes public services.
- Assigned scope applies only to view/approve/return_application, preserves explicit deny and does not authorize generic project reads or edits.
- New routed tasks require current candidate membership and non-self handling even for superusers; old tasks retain old rules.
- All reason inputs max 1000 with live count; task snapshots/history stay immutable.
- No BPMN, condition engine, multi-step or consensus workflows. No new dependencies without demonstrated need.

## Task 1: Backend and permissions end-to-end

**Files:** approval models/migrations/services plus focused `use_cases/routing*.py`, `routing_schemas.py`, API routes; IAM authorization schemas/catalog/scope evaluation/services and new migrations; annotation application/subproject/quotation use cases; corresponding backend tests.

**Consumes:** current `ProjectInitiationRequest`, `ApprovalTask`, IAM authorization evaluation and organization change lock.
**Produces:** strict OpenAPI-backed policy list/detail/options/preview/save and task reassignment preview/save services; routing-aware submission, read, todo/count and review; independent quotation bypass permission with safe rollout tooling.

- [ ] Add failing backend tests for individual/multiple/department sources, invalid users, own initiator exclusion, zero valid approvers, immutable versions, old-task compatibility, current membership/deny/expiry, assigned-only task reads, blocked project edits, reassignment and concurrent decisions. Boundary examples:
  ```python
  assert assigned_reviewer_can_read_task and not assigned_reviewer_can_read_parent_project
  assert configured_non_candidate_cannot_review_even_with_all_scope
  assert current_round_candidate_not_old_round_candidate
  assert explicit_deny_wins_over_all_and_assigned_allow
  ```
- [ ] Implement dedicated assigned-range evaluation (do not only add the scope enum); add migrations and fixed type policy persistence.
- [ ] Integrate every initiation read/write/todo entry point and freeze candidate resolution at submission. Expose current task assignment metadata via DTOs.
- [ ] Add separate `annotation.bypass_quotation_review`; implement exact, reviewable legacy-authority conversion with safe failure on nonrepresentable grants, and update explicit role initialization.
- [ ] Generate OpenAPI/client using this worktree interpreter environment; publish endpoint/DTO names and invocation examples to the report for the frontend task.
- [ ] Run relevant Pytest including existing initiation/subproject/quotation/permission regression; Ruff, check and migration drift. Commit only this task files and include exact evidence in report.

## Task 2: Configuration, task display and reassignment UI

**Files:** project settings wrapper, new focused approval configuration components, project-group entry wrapper, navigation and route registration, todo components, permission scope labels, generated client; corresponding Vitest and Playwright tests.

**Consumes:** Task 1 generated API schemas and its endpoint report.
**Produces:** working project-center configuration and assigned-task handling UI.

- [ ] Add failing tests for settings access with approval-only permissions, preservation of group settings, person/department selection and no implicit grant, preview invalidation after editing, no approvers/errors, save/version conflicts and permissions revoked during request.
- [ ] Reuse generated client and existing resource/mutation/controlled-dialog patterns. Show `assigned` as “待我审批”.
- [ ] Display frozen assignment/source metadata on initiation todos and add permission-gated reassignment with preview, version and required 1000-character reason.
- [ ] Add real isolated Playwright coverage: configure two reviewers (one non-PMO assigned-only), publish, submit ordinary and child, inspect constrained task data, one reviewer finishes, duplicate fails; reassign pending task and verify prior reviewer loses access. Confirm legacy tasks survive config changes.
- [ ] Run ESLint/TypeScript/relevant Vitest, build and the new browser flow. Commit only scoped files and report exact results.

## Task 3: Integration, review and release documentation

**Files:** ADR, runbook, README references where needed; test fixes only based on concrete failures/review.

- [ ] Run whole-feature backend/frontend verification, contract freshness and migration graph checks using disposable environment.
- [ ] Independently review whole-branch diff against the spec including candidates+permission intersection, current identity, deny, task ID/round, no automatic permission grant, compatibility and bypass conversion.
- [ ] Fix material findings with scoped tests and re-review.
- [ ] Document permissions required, policy semantics, zero-candidate recovery, precise migration/rollback and local hot-reload rollout sequence.
- [ ] Deliver tested branch and deployment boundary. No live database migration or permission conversion is silently executed.
