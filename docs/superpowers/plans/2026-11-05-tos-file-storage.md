# TOS File Storage Implementation Plan

> For agentic workers: use subagent-driven-development with sequential implementation units and independent task/final review. Steps use checkboxes. Do not read operational credentials or access real business/TOS data in subagents.

**Goal:** Route saved business files to TOS, retain cost-import evidence, migrate existing files without changing IDs or deleting originals.
**Architecture:** integration owns explicit file locations, shared TOS configuration and migration ledger; payroll owns cost-import artifacts and authorization. Existing Django Storage adapters are reused. APIs use generated clients and existing Session/CSRF behavior.
**Tech Stack:** Django5.2/Python3.13/PostgreSQL18/Redis8; React19/TypeScript/Ant Design; tos SDK already locked.
**Spec:** docs/superpowers/specs/2026-11-05-tos-file-storage.md

## Global constraints
- Isolated branch `codex/tos-file-storage` frommain `a80484c`. Current runtime is a different main worktree. No business DB/cloud writes from tests or subagents. Root owns actual credentials, cloud probes, deployment and migration.
- TOS destination is operator configuration, never hard-coded in application or frontend. User selection: `tos-muchen`, `cn-shanghai`, prefix `MUCHEN_Magement_OS`.
- Exact file checksums are SHA256. Preserve file IDs, stored relative keys, authorization/audit, source links and financial formulas. No source-document conversion, local-file deletion, global-bucket policy update or remote Git push.
- Storage network I/O must stay outside long business DB transactions. Use short atomic publication/revalidation and cleanup of only owned unreferenced uploads; failed cleanup remains observable/retryable.
- Root owns shared `integration/services.py` exports, API generation and deployment checks; task1 owns storage foundation; task2 owns payroll API/service/frontend; task3 owns migration tooling. Do not write each other's files without coordination.
- New migrations only. Migration0037 is reserved for integration file foundation;0038 for integration migration ledger. Payroll uses its next migration. Keep all existing fixtures/legacy projections working.

## Task 1: Explicit file location and owned-file foundation

Files: integration/models/files.py, models/__init__.py as needed, new migration0037; integration/storage.py; new use_cases/file_locations.py; controlled_files.py; project_tables.py; annotation output_sources.py/output_sync.py/signing_reconciliation.py; new settings/tos.py and base.py; tests for storage, controlled files and output parsing. Root adds integration service exports.

FileObject adds storage_backend (`LEGACY`, `LOCAL`, `TOS`, default LEGACY), storage_location JSON (no secrets), owner_kind (`PROJECT`, `POSITION_COST_IMPORT`, default PROJECT), owner_reference string max64. READY constraints keep all existing metadata requirements; PROJECT requires project FK; POSITION_COST_IMPORT requires null project, nonempty owner reference and explicit purpose SOURCE or CONTENT. Existing rows remain LEGACY until operator verifies actual local bytes. New project uploads capture actual backend/location. TOS location freezes endpoint, region, bucket_name, key_prefix and config_version, never credentials; LOCAL uses configured shared legacy media root, not a Windows absolute path embedded per row.

Internal/public interfaces (root exports through integration.services):
```python
capture_file_storage() -> tuple[str, dict]  # current write destination
get_file_storage(file_object) -> Storage   # LEGACY uses current default; explicit reads stay fixed
file_object_exists(file_id: int) -> bool
open_file_object(file_id: int) -> File
store_owned_file(actor, *, owner_kind, owner_reference, purpose,
                 data: bytes, original_name: str, content_type: str) -> FileObject
```
Unpublished-upload cleanup uses a committed non-READY reservation before external I/O with an exact key, bounded lease and stale-reservation recovery, at most100 items per run and5 failed retries; only owned unreferenced objects are eligible. Unsafe outer-transaction callers fail before upload. Never delete READY/referenced objects or assume an uncertain commit failed. Public service `cleanup_unpublished_files(limit=100)`, task `modules.integration.tasks.cleanup_unpublished_files_task`, Beat key `cleanup-unpublished-files`. Root enables the new schedule explicitly during rollout. POSITION_COST_IMPORT references are canonical UUID strings; project references remain positive integers. Cost file publication is idempotent per owner/purpose: fresh-authorized identical bytes reuse one READY file, different bytes conflict, and losing uploads are cleaned outside business locks.

`file_object_exists/open_file_object` are internal services for already-authorized business readers, not new unauthenticated HTTP routes. `store_owned_file` must authorize ownership before external I/O and recheck before publication. PROJECT uses existing annotation service. POSITION_COST_IMPORT delegates lazily to `payroll.services.position_cost_import_file_access(actor, archive_id, write=False, purpose=None)` produced by task2; until then deny absent authorization, never allow uploader-only fallback. Allowed cost purpose values are `POSITION_COST_IMPORT_SOURCE` and `POSITION_COST_IMPORT_CONTENT`.

Shared `TOS_CONFIG_FILE` accepts a strict JSON object: required nonempty string fields version,TOS_ENDPOINT,TOS_REGION,TOS_BUCKET_NAME,TOS_ACCESS_KEY,TOS_SECRET_KEY,TOS_KEY_PREFIX; optional TOS_ENABLED bool(defaulttrue),TOS_SECURITY_TOKEN/TOS_CUSTOM_DOMAIN strings and TOS_SIGNED_URL_EXPIRE_SECONDS int60..3600. Expose TOS_CONFIG_VERSION. Explicit invalid/missing configured file fails safely; retain current env-only development support. No arbitrary settings update or secret-bearing exception output.

- [x] Add failing tests for explicit LOCAL reads while default is TOS, TOS snapshots independent of changed global destination, missing object has no fallback, safe keys, secret-free locator, valid/invalid shared config and upload failure cleanup.
- [x] Implement location fields/migration and helper dispatch, keeping default_storage for LEGACY compatibility and current write choice. Cost source CSV max1MiB remains task2 authorization/validation responsibility; all helpers reject unsupported owner/purpose combos.
- [x] Route controlled downloads/previews, reference existence and output file parsing through stored locations. Add optional `file_id` to inspect_project_output_file while preserving existing key-based compatibility; production FileObject call sites pass it. Signing reconciliation calls integration public existence service. SIGNING/INVOICE confirmation in project_signing_management.py,group_invoices.py,settlements.py prepares a server-local `prepare_file_reference` proof outside the business transaction and passes it to `validate_file_reference(prepared=...)` for fresh metadata/authorization verification inside. Invalid proof returns409; never perform a replacement network probe under the business lock. Preserve existing idempotent replay rules.
- [x] Validate real behavior with cases such as:
```python
assert downloaded_bytes == original_bytes
assert file_object.pk == original_id
assert TOS_unavailable_raises_and_does_not_create_READY_row
assert explicit_LOCAL_row_reads_local_even_when_default_TOS
```
- [x] Run isolated relevant tests and Ruff/check/drift; independent task review before task2.

## Task 2: Cost CSV source and applied-content archive

Files: payroll/models.py and new migration; new use_cases/position_cost_import_files.py; payroll use_cases/position_cost_maintenance.py, position_costs.py only where a narrow transaction boundary is required; payroll/services.py, api.py, schemas.py; position-costs/api.ts and ImportHistory component (extract if needed); relevant backend/frontend tests and scoped browser case.

Introduce payroll PositionCostImportArchive with UUID id, actor, scoped company nullable for global scope, original_file/submitted_file FKs to integration.FileObject, content checksum, status, original preview digest, result JSON and timestamps. A nullable protected source_archive self-FK separates the immutable original-source container from deterministic submission attempts. Attempt identity includes source UUID (or actor/company for text-only), content SHA256 and preview digest; completed receipt replay cannot reapply costs. Keep actual CSV bytes only in file storage, not archive JSON. Existing completed cost batch receipts/formulas remain authoritative.

Interfaces:
```python
upload_position_cost_import_file(actor, upload) -> dict # archive_id,original_file_id,original_name
position_cost_import_file_access(actor, archive_id, *, write=False, purpose=None)
import_position_costs(actor, *, content, apply=False, preview_digest=None, archive_id=None) -> dict
```
Access: current view+import authority and same applicable company scope; original uploader or an all-company cost administrator may read an archive; an explicit deny/revocation still rejects. Source artifacts never inherit project-wide permission. Authorization/actor refresh occurs before upload/download and again before business publication.

API adds POST `/payroll/position-costs/import/file` multipart file -> archive metadata. GET `/payroll/position-costs/import/archives` returns paginated completed import archives (id,original name,created time,actor name and original/submitted file IDs; no raw CSV or costs). Existing JSON import adds optional UUID archive_id. Responses add optional archive_id, original_file_id, submitted_file_id. A selected file is uploaded once and retains its archive_id while the user edits content; selecting another source replaces it. Text-only import creates an archive on apply. Valid preview and existing digest/version rules remain required. Save submitted UTF8 CSV before applying cost changes; on validation/conflict/storage failure do not apply business changes, retain meaningful retry state. Repeated apply with same archive/content/digest returns same receipt and file links without duplicate costs/files. All-unchanged imports also retain evidence and are idempotent.

- [x] Write RED cases for original != edited bytes, text-only import, unauthorized/cross-company file download, stale preview, upload failures/no cost writes, duplicate confirmations, all-unchanged imports, and permission revocation during slow upload.
- [x] Implement archive services with small DB transactions and existing cost import helper inside a final publication transaction; never move network upload into current @transaction.atomic import core. Cross-module FileObject writes use integration.services only.
- [x] Update UI with source upload state, controlled file links, saved receipt and a compact 导入记录 tab within the existing import modal; keep CSV text editing and preview. A file change/late response cannot attach wrong archive; submit is disabled until selected file upload is confirmed. Failure preserves editable text.
- [x] Root regenerates OpenAPI/client before TS consumers. Run focused backend, Vitest, ESLint/TypeScript and browser import/archive flow; independent review.

## Task 3: Resumable storage inventory and migration

Files: new integration/models/file_migrations.py exported in models/__init__.py; migration0038; use_cases/file_migration.py; management/commands/migrate_business_files.py; tests/test_file_migration.py; deploy/project-jobs/runtime_checks.py and scripts/tests/test_project_jobs.py; docs/runbooks/tos-storage.md.

The existing ProjectIncentiveAttachment binary registry also needs explicit storage_backend/storage_location fields in the new migration. Route its downloads, cached reuse and unpublished cleanup through the frozen locator, capture locations on new uploads, and include locator in download revalidation. Include registered incentive attachment rows in migration items via an optional FK, including retained historical versions; never classify their keys as unregistered. Preserve sensitive attachment authorization. This covers already stored binaries, not converting external document links.

Persist operator-owned batch and item records. Batch stores actor, safe source profile, frozen target locator, state and counts; item stores optional FileObject FK, relative source path, expected size/SHA256, stable target key, source location fingerprint, state/error code/attempts. No credentials or file contents in ledger. Commands go through integration.services: `create_file_migration_inventory(actor)`, `register_local_file_locations(actor,batch_id)`, `run_file_migration(actor,batch_id,limit=100)`, `file_migration_status(actor,batch_id)`. Inventory/run use a frozen target snapshot built from validated TOS configuration even while default writes remain LOCAL; do not confuse current default storage with migration destination. Root supplies real active admin at deployment; management command `--actor` requires active true superuser for migration tooling, no fake identities or privilege grants.

CLI contract:
```text
python manage.py migrate_business_files inventory --actor ID
python manage.py migrate_business_files register-local --actor ID --batch UUID
python manage.py migrate_business_files run --actor ID --batch UUID
python manage.py migrate_business_files status --actor ID --batch UUID
```
Inventory is read-only for business records but writes its own audit/ledger. Determine legacy local ownership only from a file within resolved MEDIA_ROOT whose size+SHA256 match stored metadata. Recheck before upload/publish. All unregistered regular files under the root appear as separate inventory items; known UPLOAD_CLEANUP_PENDING object keys are excluded from unregistered-file migration; reject symlinks/out-of-root paths. Registered target keeps original key; unregistered target `legacy-unregistered/<SHA256(relative-key)>/<content-SHA256><extension>` (stable across repeated inventories) stays private and is not added as a public FileObject. Frozen target must match operator-approved current config before execution. No delete command in this version.

- [x] RED tests: mixed LOCAL/TOS/LEGACY records, partial failure and resume, existing identical object accepted, existing different object rejected, source changed after inventory, FileObject changed after upload, symlink escape, unregistered files, no current-table mutation before verification, missing credentials and invalid bucket errors safe, concurrent duplicate execution idempotency.
- [x] Upload exact target keys without Storage.save collision renaming; forbid overwrite. Always read remote bytes and verify full SHA256/size before short locked FileObject location update. No TOS→LOCAL silent fallback. Failed items remain retryable; original local bytes stay untouched.
- [x] The explicit register-local command backfills confirmed LEGACY locations to LOCAL before enabling TOS writes and advances item fingerprints atomically. It performs content checks outside DB locks and verifies metadata again under a short lock. Backfill only proven records; unresolved LEGACY files block readiness/cutover. Never let changing global STORAGES reinterpret unverified old files. For staged rollout, support explicit inventory registration before TOS default is activated.
- [x] Update runtime check to validate selected backend/profile and scratch usability; TOS-only operation cannot require a writable MEDIA_ROOT. Keep legacy media available while any registered files remain LOCAL and allow post-cutover removal only after explicit operator confirmation outside this task.
- [x] Run isolated tests, tool tests and independent review; root owns cloud execution.

## Task 4: Integration, real destination verification and rollout
- [x] Freeze APIs, regenerate contracts/client, run required static/type/build/check/drift and focused cross-task regression; final whole-branch review.
- [x] Reuse current private credentials file, fixed selected bucket/region/prefix, and no global policy mutations. Probe upload/readback/delete only a unique synthetic object under the selected prefix; do not read other prefixes. Record only safe result metadata.
- [x] Integrate reviewed source with current main preserving other chats' changes, freeze local commit for immutable image. No remote push. Before live migration re-evaluate pending Django migrations and full fleet settings, including recent IAM tenant configuration, notification monitor and other legitimate runtime changes.
- [x] Apply schema and register proven local locations with TOS writes still off. Generate actual migration inventory; copy/verify every item; publish locations; configure all consumers consistently for future TOS writes. Ensure migrations, code and containers refer to the same version. Do not delete local originals or mutate source Feishu links.
- [x] Verify real file readback for registered items, quarantined inventory completeness, authorized preview/download response behavior, backend output parser via stored locator, new file upload destination and failure handling, cost-import evidence without creating unwanted real cost data, and both local/LAN readiness. Report exact results and any limitation.

### 2026-11-05 本地与局域网交付结果

- 业务代码冻结于 `300ab9ba14b1add96f7820891eee90962d58b108`，已合入本地 main；未推送远端。Worker/Beat/提醒观察进程使用同版不可变镜像，本地与局域网 Web 使用 main。
- 已执行 integration 0037、0038 及 payroll 0010。迁移前数据库备份与 Beat 状态备份保存在私有运行目录。
- 实际迁移322个文件、55,261,659字节：252个已登记业务文件保持原ID与关联，70个未登记文件进入私有隔离归档。全部完成复制及完整SHA256/大小校验，随后再次逐项核对322份本地原件及322份远端内容。未删除本地原件。
- 一个约20MB文件发生网络超时，单项重试后完成；最终失败、待处理和未解析LEGACY均为0，登记文件LOCAL依赖为0。迁移审计使用用户指定的现有管理员，没有授予新权限。
- 默认存储已统一切换到TOS，配置版本 `mmos-tos-20261105-1`。Web、Worker、Beat目的地指纹一致；新增未发布文件清理计划已启用，原15个计划保留。
- 实际授权下载、产出表解析及新文件上传/读回通过；本地4185、局域网4175页面与后端8092/8085健康检查通过，两条现有任务队列往返通过。
- 成本原件/提交内容、越权拒绝及故障恢复使用隔离数据库验证，没有为验证创建真实成本数据。最终本地集成回归329项通过；后续两个局部修复分别通过62项和32项相关回归，静态检查、类型检查、相关Vitest、构建和5项成本导入浏览器测试通过。没有声称完整远端CI通过。
- 真实提供方联调修复：TOS缺失对象的HEAD可能返回无错误码的404；须先验证同一桶可访问，再认定对象不存在，其他权限/网络/桶错误继续抛出。
- 本机旧Windows PowerShell启动环境存在JSON配置解析差异；私有服务启动器转交已验证的PowerShell 7运行。未修改机器级执行策略。

操作清单、原始校验报告、部署配置和回退材料保留在私有运行目录；凭据不进入仓库。后续回退须保留显式TOS位置读取能力，不能单独关闭TOS配置或切回不认识位置字段的旧代码。
