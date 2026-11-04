# Output Person Types Implementation Plan

> For agentic workers: use subagent-driven-development with task and final reviews. Do not commit or deploy automatically.

**Goal:** Replace the fixed external output-type allowlist with versioned settings and safe historical reclassification.
**Architecture:** Annotation owns a stable type registry, unique aliases and immutable registry revisions. Sync writes a per-fact classification snapshot; financial and project reads consume it without DB queries per fact. Original source identity remains separate from billing identity. Existing services own all writes and recalculation.
**Tech Stack:** Django 5.2/Python3.13/PostgreSQL18, React19/Ant Design, generated Ninja client.
**Spec:** docs/superpowers/specs/2026-11-04-output-person-types.md

## Global constraints
- Preserve raw values, current/historical identity proofs, manual external assignments, explicit permission denies, frozen financial formulas and 方案一 legacy rate fallback.
- Never use live registry lookups inside a row loop or silently reinterpret old records. Configuration persistence is not historical application.
- All API functions delegate via annotation.services; root registers routers and service wrappers and generates contracts.
- Data limit 10000 per reclassification preview, 100 displayed details, 30 minute expiry, one explicitly selected project/current logical source per preview. UI explains unimported errors require a source resync.
- Type names max64, aliases max128, source person_type field expands to128. Stable billing_key max32 retains seeded literal names; fresh type code generated server-side. Reserved normalized aliases: 内部, internal, 外部, external, 项目汇总, summary.
- No automatic permission group grants. New configure permission is manual-assignment-only in conversion readiness. Active superusers can operate; project-output readers can read names; only configured operators can mutate/preview/confirm, with project data scope rechecked for previews.
- Isolated worktree branch codex/output-person-type-settings, base0406576. Shared private test containers mmos-person-types-test:29192 (user/password person_types_test), mmos-person-types-redis:29214. Each task uses distinct base database and Redis slots. Never load business runtime environment for tests.

## Task 1: Registry, persistence, configuration API and authorization
Files: new annotation/models/output_person_types.py; modify models/output_facts.py and models/__init__.py; new migration0106_output_person_types; new use_cases/output_person_type_registry.py and output_person_type_settings.py; new output_person_types_api.py and output_person_types_schemas.py. IAM catalogue/conversion/capabilities and audit whitelist updated by task1. Root alone edits services.py/api.py and generated files.

Interfaces produced:
```python
registry_snapshot() -> dict # {version:int, types:[{id,code,billing_key,name,aliases,enabled}]}
resolve_type(value, snapshot, *, include_disabled=False) -> dict | None
normalize_type_alias(value) -> str # trim/casefold, no interior whitespace deletion
person_type_permissions(actor) -> dict # can_view, can_manage
require_person_type_access(actor, *, manage=False)
list_output_person_types(actor, *, search='', status='', offset=0, limit=20) -> dict
create_output_person_type(actor, *, name, aliases, enabled=True, notes='', registry_version) -> dict
update_output_person_type(actor, type_id, *, name, aliases, enabled, notes, version, registry_version) -> dict
```
registry_snapshot/resolve_type live in output_person_type_registry.py; settings operations in output_person_type_settings.py. Include billing_type_options() returning [{value:billing_key,label:name,enabled:bool}] for all types (caller can filter).

Models: OutputPersonType(code unique,name,billing_key unique,enabled,notes,version,updated_by nullable,updated_at); OutputPersonTypeAlias(type FK,normalized unique,value,enabled); OutputPersonTypeRegistry(singleton pk1,version); OutputPersonTypeRegistryRevision(version unique,snapshot JSON,actor nullable,created_at); ProjectOutputFact.person_type_snapshot JSON default{}. Also define OutputPersonTypeReclassification(id UUID,actor,project,date_from nullable,date_to nullable,registry_snapshot JSON,source_version,logical_source_id,fingerprint,preview JSON,result JSON default{},status PREVIEW/APPLIED,created_at,expires_at,confirmed_at nullable,idempotency_key UUID nullable unique).

API prefix /output-person-types on annotation router:
- GET '' response OutputPersonTypeListOut {items,total,revision,can_manage}. Row OutputPersonTypeOut {id,code,billing_key,name,aliases,enabled,notes,version,updated_by_name,updated_at}.
- POST '' body OutputPersonTypeCreateIn {name,aliases,enabled,notes,registry_version}; row response.
- PATCH '/{type_id}' body OutputPersonTypeUpdateIn adds version; row response.
- New permission annotation.configure_output_person_types scope all, integrated. PM view via existing output-read capability. Superuser guard still active/account authorization aware.

- [x] Write failing tests for seed13, duplicate normalized aliases/reserved names, atomic optimistic registry/type versions, rename preserves old name as alias+billing_key, deactivate/reactivate, immutable version snapshots, read vs mutation permission and explicit deny.
- [x] Implement models and migration without rewriting historical facts/rates; lock singleton for all updates and consistent snapshot capture. Alias reservations retained on removal, no cross-type reassignment. No business writes during GET.
- [x] Run isolated tests pt_registry Redis0/1/2, Ruff/check/drift; report service wrappers needed. Seed models exported before task2.
- [x] Task review before continuing.

## Task 2: Snapshot-aware sync and safe reclassification
Files: output_person_types.py classifier; output_normalization.py; output_sync.py; external_output_identity.py; new output_person_type_reclassification.py, output_person_type_reclassification_api.py/schemas.py; task2 tests. No changes to operations/financial consumer files (root task3).

Interfaces produced:
```python
classify_output_person(fact, verified_person_type=None, *, registry=None) -> PersonClassification
external_billing_category(fact) -> str # snapshot billing_key or legacy category, '' unresolved
recognized_external_type(fact) -> bool
build_person_type_snapshot(fact, registry, *, previous=None) -> dict
# snapshot {revision,source_kind,reason,type_code,billing_key,type_name}; preserve current master conflicts
```
Keep EXTERNAL_TYPES as immutable legacy compatibility only. `external_category` remains literal source identity semantics (never replace with mutable display name or billing_key). Custom external source literal must produce a stable identity on subsequent syncs. Snapshot reads of historical records must stay deterministic without loading registry.

Capture registry once into job.frozen_source['person_type_registry'] at first execution before I/O, retain on retry. Pass registry to prepare/normalizers. Include fact snapshot in change detection/revisions. Do not let metadata affect source record fingerprint or create duplicate row keys. Preserve exact old fact person_key and manual subject for unchanged source identity. Unknown unbound rows report errors; explicit external with unknown subcategory stays external with unknown billing category, not a zero rate. Existing disabled type may retain prior valid snapshot only when raw identity/classification inputs still agree.

Preview API:
- GET /output-person-types/reclassification-projects?search=&offset=0&limit=20 -> OutputPersonTypeProjectListOut {items:[{id,name,code}],total} authorized output projects.
- POST /output-person-types/reclassifications/preview {project_id,date_from?,date_to?} -> OutputPersonTypePreviewOut {id,project_id,project_name,registry_version,total_count,changed_count,conflict_count,unchanged_count,affected_report_count,items:[{fact_id,person_name,work_date,source_type,source_external_type,before_kind,after_kind,type_name,reason,can_apply}],items_truncated,status,expires_at}.
- POST /output-person-types/reclassifications/{preview_id}/confirm {idempotency_key:UUID} -> OutputPersonTypeApplyOut {id,status,updated_count,conflict_count,affected_report_count}.

Public service implementation names: output_person_type_reclassification_projects, preview_output_person_type_reclassification, confirm_output_person_type_reclassification. Store fingerprint of source/config, selected facts including updated_at/snapshot/raw identities and external mapping/subject versions. Confirmation locks project plus preview, rejects active queued/running/pending approval sync and stale revision/data, permissions rechecked. Conflicts never mutate facts; valid updates maintain identities and audit before/after, idempotently. External reconciliation uses current annotation service conventions; HR never written. Invalidate affected report windows through existing services after confirmation, preserve old results/history; avoid partial mutation on downstream conflict.

- [x] Failing tests for custom type/alias sync, raw field preservation, old snapshot stability after rename/disable, mixed valid/unknown rows, internal identity conflict, schema missing columns, concurrent config change/retries, BASE/SHEETS keys, no duplicate manual split subjects.
- [x] Failing preview/confirm tests for permissions, pagination/scope, max rows, current source only, expiry/staleness, idempotency, transaction rollback, report snapshots unchanged until existing recalculation.
- [x] Implement and run pt_sync Redis3/4/5. Task review.

## Task 3: Financial and metric consumers (root)
Files: operations/sources.py, aggregation.py, source_maintenance.py, source_reads.py where projection/fingerprint requires; operating_sources_schemas.py; project_metrics.py and output_participation.py only if required; services/api registration.

- [x] Add behavior tests: custom registered category+project rate computes, missing rate remains missing, rename preserves price and snapshots, frozen legacy category remains readable, 方案一 fallback and trial fee unchanged, no N+1.
- [x] Operations use external_billing_category(fact), recognized_external_type(fact); add explicit recognized-type flag to OutputRow when necessary, pure aggregation must not query registry.
- [x] Project source API keeps person_types (billing keys) and adds person_type_options [{value,label,enabled}]. Existing stored disabled rates editable; new rate types must be enabled. Never change formulas or use quotation as cost.
- [x] Include snapshot evidence in source fingerprints so resync/reclass invalidates stale calculations, without reinterpreting saved results on a config-only edit.
- [x] Preserve replaced calculation results in OperatingReportCalculationSnapshot (report, calculation_version unique, result JSON, computed_at, archived_at). Task1 includes this model in0106; root archives under the report lock before publishing a new result. Existing OperatingReportEvent only stores field names, so it cannot fulfill result-history preservation by itself. Empty legacy fact metadata must not alter the existing source fingerprint.
- [x] Generate OpenAPI/client once task1+2 routes registered. Run pt_integration Redis6/7/8 focused regression.

## Task 4: Settings UI and reclassification flow
Files: new feature output-person-types API/settings/editor/preview; project-groups/ProjectGroupSettings.tsx, navigation visibility/capability condition; operations/ProjectPricingSettings.tsx; frontend tests and scoped Playwright.

- [x] Settings tab readable by output viewers, editable only configure_output_person_types. Use generated API client, list search/status/page; modal name, multiple aliases, enabled, notes; show fixed 外部人员, generated code, modifier/time.
- [x] One request per submit with lock/ref; preserve input on validation/409, explain refresh; 401/403/permission events revoke editing+close preview. No fabricated fallback values after request errors.
- [x] Reclassification modal select one authorized project, optional dates, fetch preview then display changes/conflicts and affected reports; explicit confirm applies valid rows. No automatic Feishu reads or writes. Explain unimported errors need resync.
- [x] Dynamic type options display current names but submit immutable billing key; show disabled historical chosen value without enabling new disabled choices.
- [x] Vitest settings/permission/scope/confirm/409 and Playwright flow, desktop/mobile. Task review.

## Final integration
- [x] Ruff, Pytest relevant suites, Django check/migration drift, ESLint/TypeScript/Vitest, relevant browser flows, OpenAPI/client check.
- [x] Review migration forward/reverse and legacy seed compatibility. New task no real database migrations or source sync.
- [x] Whole-branch review, update this checklist/results; keep work uncommitted until user requests commit.

## Completion evidence — 2026-11-04

Implemented on `codex/output-person-type-settings`, based on `0406576`. All implementation and independent task/whole-branch reviews complete with no remaining findings. The user requested a local commit after implementation; merging, pushing and deployment remain separate steps.

- Registry review: 39 isolated backend tests; concurrent writers, migration reverse/reapply and seed compatibility verified.
- Sync/finance review: 104 final isolated backend tests, plus 5,324 legacy classifier parity inputs. The earlier broad regression run passed 343 tests; final fixes were rechecked by the narrower final runs. These counts overlap and must not be added as unique coverage.
- Root HTTP integration: two real session-authenticated tests cover actual Ninja routing, settings mutation, stale409, preview serialization, confirmation/replay and401/403 refusal.
- Frontend:81 focused Vitest tests and5 mocked Playwright workflows passed; independent review reran the81 tests. Final wording-only changes rechecked by one relevant Vitest and one relevant Playwright case.
- `pnpm verify:static`, `pnpm typecheck`, `pnpm build:web`, Django system check/migration drift and `pnpm contracts:check` passed. Generated paths have no removed or changed existing endpoints. No complete remote CI claim.
- Desktop/mobile screenshots reviewed; mobile preview child-boundary regression fixed. Browser requests use synthetic HTTP fixtures; no live Feishu source changes were performed.

### Usage and delivery boundaries

After migration/deployment, open 项目中心 → 项目配置 → 产出人员类型. Active superusers or explicitly authorized configuration operators can maintain types; output readers can view them. Reclassification additionally checks the selected project's actual output data scope. New configuration permissions are never automatically granted to existing groups.

New types become available for subsequent sync and project cost-rate configuration. Historical imported records require project-scoped preview and explicit confirmation; rows rejected before import require a source resync. Saving a type alone never reinterprets historical data. Missing cost rates remain incomplete, not zero.

Implementation decisions: registry applies globally; each preview is restricted to one current project source, optionally dates (10,000 records maximum,100 preview details,30minute validity). Old successful financial results are archived before recalculation replaces them. The coupled sync/financial integration was implemented and reviewed as one unit. Local review artifacts are retained as supplementary evidence; the verification summary above accompanies the implementation commit.
