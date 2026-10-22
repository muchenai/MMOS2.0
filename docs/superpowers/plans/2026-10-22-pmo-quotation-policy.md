# PMO Quotation Policy Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restrict default PM quotation and all new PM subproject initiation, retaining PMO inline child pricing and introducing configurable quotation approval decisions.

**Architecture:** IAM continues owning permissions; approval owns three fixed quotation policy kinds, immutable versions and frozen candidate assignments; annotation owns all business transitions. Frontend consumes server capabilities and generated contracts. No changes to the business database or serving processes.

**Tech Stack:** React 19 + TypeScript + Vite + Ant Design; Python 3.13 + Django 5.2 + Ninja + ORM; PostgreSQL 18, Redis and Celery.

**Spec:** `docs/superpowers/specs/2026-10-22-pmo-quotation-policy-design.md`

## Global Constraints

- 子项目只能由 PMO 发起，PMO 指定项目经理，并在同一立项表单填写初始报价。PM 不能发起子项目，但仍可以担任子项目经理。
- 报价由被授权的 PMO 人员维护；报价写入、报价审核、报价免审是不同能力。
- 不修改真实业务库授权、不运行真实业务库迁移、不切换运行服务；这些是后续独立发布动作。
- 不引入多级审批、会签、条件表达式或新的业务模块。
- 新增 migration，不改已应用迁移；严格 DTO，重新生成 OpenAPI 与 API Client。
- 提交前运行 `pnpm verify:static`；如改检查工具再运行 `pnpm verify:test-tools`。
- Work only in `C:/Users/Administrator/.codex/worktrees/pmo-quotation-policy/Intelligent Business Analysis Platform` on `codex/pmo-quotation-policy`.
- Follow TDD: record expected failing test output, then implementation and passing output. Use the isolated test environment in this plan's ignored SDD workspace, never load the root/business `.env`.
- Each task writes its report, self-reviews, verifies and commits only its changes; no subagent may spawn other agents. The controller handles independent reviews.

### Task 1: Fixed quotation policy, configuration API and frozen routing foundation

**Files:**
- Modify `apps/erp-server/src/modules/approval/models.py`, `services.py`, `api.py`, `routing_schemas.py`, `use_cases/routing.py` only where required to reuse candidate utilities.
- Create `apps/erp-server/src/modules/approval/quotation_policy_schemas.py`, `use_cases/quotation_policies.py`, `use_cases/quotation_routing.py`, new migration and `apps/erp-server/tests/test_quotation_policies.py`.
- Modify `apps/erp-server/src/modules/audit/services.py` only for required whitelisted policy audit keys.
- Generate `contracts/openapi/schema.json` and `packages/api-client/src/generated/schema.d.ts`.

**Interfaces:**
- Fixed kinds: `ORDINARY_QUOTATION`, `SUBPROJECT_INITIAL`, `QUOTATION_AMENDMENT`.
- Modes: `REQUIRED`, `AUTHORIZED_BYPASS`; unconfigured defaults to the latter without inventing candidate grants.
- Export through `approval.services`: `quotation_policy_list(actor)`, `quotation_policy_detail(actor, kind)`, `preview_quotation_policy(actor, kind, data)`, `save_quotation_policy(actor, kind, data)`.
- DTO input: version, mode, person_ids, departments (id/include_descendants), reason; save adds preview_token. Reuse existing option endpoints and candidate output shape.
- Expose `quotation_policy_decision(actor, kind, owner_person_id, *, has_bypass=False, for_submission=False)` returning a dictionary with `kind`, `mode`, `direct`, `policy_version_id`, `candidates`. `direct` means mode allows bypass AND caller has_bypass. Annotation must establish write permission separately.
- Expose `freeze_quotation_routing(task, decision)` to bind the exact decision version/candidates; never resolve the current version again after business writes.
- Expose `quotation_task_review_allowed(actor, task, *, owner_person_id, decision='APPROVE')`: for quotation-policy tasks check frozen candidate membership, live identity/membership, action and object scope, exclude initiator; for legacy tasks return a neutral gate (true) so existing business authorization remains authoritative. No implied read grants.
- Expose metadata helper `quotation_task_assignment_metadata(actor, task)` compatible with existing candidate UI plus explicit routing mode; support quoted-task reassignment through public services with preview/version/reason checks.
- New policy version FK is independent of the existing project policy version FK; existing rows and IDs remain intact. Reuse candidate membership/source checks and ProjectTaskAssignment where safe, factoring common utility without copying entire routing module.
- API prefix `/approvals/quotation-policies` with list, kind detail, kind preview and kind PUT. Configuration uses existing `approval.configure_project_approval`, reassignment uses `approval.reassign_project_approval`; authenticated active superuser may configure but never bypass candidate gates.

- [ ] Write focused behavioral tests first. Representative assertion using existing `create_ready_actor`/`grant_operation` fixtures:

```python
data = dict(version=0, mode='REQUIRED', person_ids=[reviewer_person.pk], departments=[], reason='test')
preview = services.preview_quotation_policy(admin, 'ORDINARY_QUOTATION', data)
services.save_quotation_policy(admin, 'ORDINARY_QUOTATION', data | {'preview_token': preview['preview_token']})
decision = services.quotation_policy_decision(submitter, 'ORDINARY_QUOTATION', owner.pk, has_bypass=True, for_submission=True)
assert decision['direct'] is False
assert decision['policy_version_id'] is not None
```

- [ ] Run `uv run --locked pytest tests/test_quotation_policies.py -q` with isolated env; capture RED (missing public service initially is acceptable only as initial contract failure, follow with real branch and persistence assertions).
- [ ] Implement strict policy models, new migration, versioned publish preview, candidate evaluation, decision and freeze helpers, API and exports. Permission mapping: ordinary = view_project/view_quotation/review_quotation; amendment = corresponding modification review; child = application read/approve or return plus quotation read/review. Evaluate explicit denies and owner scopes correctly. Use existing structure mutation lock for configuration vs submission serialization.
- [ ] Test REQUIRED overrides bypass, authorized bypass respects denial, no reviewer and self-only reviewer blocks, preview tampering and stale versions block, membership changes cannot grant access, frozen policy unchanged after publish, unauthorized API calls rejected, reassignment checks live authority. Child action requires both relevant application action and quotation action.
- [ ] Run focused tests plus `tests/test_project_approval_routing.py`, Django check/drift and contract generation. Run static gate, commit and report interface details and red/green evidence.

### Task 2: Integrate quotation policy into all business write/read paths

**Files:**
- Modify annotation `use_cases/quotations.py`, `quotation_queries.py`, `quotation_reviews.py`, `quotation_amendments.py`, `quotation_amendment_queries.py`, `subproject_applications.py`, `subproject_reviews.py`, `applications.py`, `pmo_initiation.py`, `file_access.py`, `access.py`, `project_read_authorization.py`, `subproject_queries.py`, and their schema/capability projections as needed.
- Modify approval `services.py`, `use_cases/todos.py`, `use_cases/dispatcher.py`, `use_cases/routing.py` for consistent task gates, lists/counts/details and reassignment metadata.
- Tests: create `tests/test_pmo_quotation_policy_flows.py`; adjust existing quotation/subproject/PMO fixture expectations deliberately where requirements changed. Keep old-task tests exercising actual legacy tasks, not accidentally new drafts.

**Interfaces:**
- Consume Task 1 decision/freeze/review helpers exactly; write permission stays in annotation before policy evaluation. Capture policy version/decision in audited submission/response; not in client-controlled fields.
- Extend existing application/quote capabilities rather than calculate permissions in React. Child capabilities must distinguish edit, submit-for-review and direct create. Quote/amendment capabilities must respect REQUIRED and frozen review candidates.
- New child submit and direct paths both call the same business validation and policy decision. Require PMO initiation eligibility + subproject scope + quote read/write scopes using responsible PM before Project exists. Assigned PM requires existing valid identity/project view, NOT create_subproject or quote permission.
- Child review task remains PROJECT_INITIATION; new marker identifies composite quotation-policy task; only freeze new quotation policy, not legacy project routing simultaneously. Legacy child pending tasks remain under old gates.

- [ ] Test first: normal PM with old create_subproject self cannot save or submit a new child; PMO can assign that same PM. REQUIRED child submit produces only SUBMITTED application plus one task, no Project/ProjectQuote; approval creates exactly one matching project/quote/source application; direct endpoint with REQUIRED rejects. Legacy PM pending child can be returned/handled under existing valid frozen gates without enabling new PM drafts.
- [ ] Run focused tests and record RED; implement minimal shared annotation helpers and integrate all endpoints. New child creation with AUTHORIZED_BYPASS still requires independent quote bypass, never inferred from direct_create_project or reviewer permission.
- [ ] Wire ordinary and amendment submission through decisions; enforce no candidates before mutating state. Explicit conflicting `direct` requests fail; direct-only amendment permission cannot silently become request permission. Preserve all financial preview/version checks and signing checks.
- [ ] Enforce frozen candidate gate on mutation, capabilities, todos list/count/detail and project-origin read actions. Attachments retain independent scope; disabled PM entry does not break owned-project viewing. Add query-budget regression for list paths (avoid per-row policy fetches).
- [ ] Add regression assertions for policy version freeze, self-review denial, stale draft identity, bypass parameter tampering, idempotent replay and concurrency; preserve stable child event/source snapshot and existing historical money adjustments.
- [ ] Run relevant backend suites, check/drift, contract generation, static gate; commit and report. State exact response fields UI must consume.

### Task 3: Role templates and controlled permission convergence tooling

**Files:**
- Modify `iam/use_cases/project_roles.py` and other existing PM template creation/default paths discovered by permission-code search.
- Create `iam/use_cases/quotation_permission_transition.py`, management command `preview_quotation_permission_transition.py` (preview only by default; explicit apply option with fingerprint), tests `tests/test_quotation_permission_transition.py`; export through `iam/services.py`.
- Add `docs/runbooks/pmo-quotation-policy.md` with upgrade and safe transition procedure; no real grants applied in this task.

**Interfaces:**
- `preview_quotation_permission_transition(actor)` lists explicit grant sources, affected PM defaults, pending PM drafts/tasks, multi-role/superuser/individual exceptions and impact counts without exposing secrets.
- `apply_quotation_permission_transition(actor, fingerprint, changes)` applies only exact chosen source changes through IAM public mutation services in an atomic, version-checked and audited operation. Input identifies grant sources/operations, not arbitrary users inferred from names. Never automatically assign new authority or modify unrelated scopes/denies/expiry.
- PM defaults remove quote write and child create; quote read retained. Existing roles do not silently mutate just by invoking initialize roles. New template behavior and existing grant transition are distinct.

- [ ] RED tests verify a newly initialized PM has view but no quote write and no child create, PMO defaults retain independently assigned abilities; change previews show exception sources; stale fingerprint fails; only selected source effects change and audit exists.
- [ ] Implement minimal preview/apply using existing authorization preview/save conventions; reject ambiguous legacy sources rather than guessing. Commands must default dry run and require explicit applying actor and accepted preview fingerprint.
- [ ] Test preserves unrelated grants/denies/expiry, multi-role personnel, inactive grants and scope; report any impossible source conversion as an explicit unresolved preview item that cannot apply.
- [ ] Update runbook on historical PM drafts, existing pending tasks, old child routing, deployment order and rollback limitations. Include current first quote independent bypass semantics, replacing stale edit+review implies bypass prose where touched.
- [ ] Run focused IAM/permission regression suites plus static; commit and report.

### Task 4: Frontend settings, capability-driven forms and end-to-end verification

**Files:**
- Create `features/approval-routing/QuotationPolicySettings.tsx` and focused tests; modify routing API/editor reuse and project configuration page integration.
- Modify `features/projects/SubprojectApplication.tsx`, list/detail entry capabilities and tests; quotations actions/form/amendment UI plus todo assignment presentation and tests.
- Add `tests/e2e/project-specs/pmo-quotation-policy.spec.ts` and fixture support through existing isolated E2E runner only; update runbook/report docs with screenshots and verified outcomes.
- Generated contracts/client from Tasks 1-2 are authoritative.

**Interfaces:**
- Consume generated policy list/detail/preview/save, server can_edit/can_submit/can_direct/can_review decisions and deny reasons. Never infer authorization or exemption from department names, PM flags or client direct inputs.
- Reuse current neutral AntD settings layout and heights; clear policy kind labels, mode radio/select, searchable people/departments, preview exclusions, version/reason and publish feedback. Separate old child routing history from current combined policy.
- Child defaults: PMO inline pricing with customer/PA/QA editable retained, PM selector retained; ordinary PM new entry absent/forbidden but existing permitted records read-only. Buttons indicate submit-for-review versus direct project+quote creation based on backend.

- [ ] RED frontend tests exercise actual page controls and API boundary responses: PM denied child form; PMO mandatory review uses review submit action; bypass uses direct confirmation; mode edits require preview and publish; unauthorized/error/version-stale responses do not show success; permissions-changed clears stale actions.
- [ ] Implement minimum settings and action changes, preserving draft values and existing features; add labels/status feedback for composite pending tasks.
- [ ] Verify focused tests then all frontend Vitest, TS, ESLint and build. Regenerate contracts if necessary, check no drift and run `pnpm verify:static`.
- [ ] Run backend full suite once against isolated PostgreSQL18, Django check and makemigrations drift. Investigate failures; do not weaken authorization assertions to pass.
- [ ] Run actual browser E2E for normal PM read-only, PMO child inline direct quote, REQUIRED child frozen submission then other-user review, ordinary quote and amendment policy override. Save actual screenshots in ignored evidence directory, not screenshots of mocks. Do not use business accounts or write live projects.
- [ ] Write evidence report distinguishing test suites, screenshots, unresolved limitations, and undeployed state. Commit after validation. Controller performs broad branch review; no merge, push or service switch in this task.
