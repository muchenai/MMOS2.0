# HR Approval Execution Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement task-by-task.

**Goal:** 在既有飞书接收和 HR 服务上实现启用后新审批按日期自动生效及可核验的页面。
**Architecture:** 不可变观察 Inbox + 官方读取确认 Inbox + 独立执行策略/任务，复用 ApprovalEvidence 和 HR 原子服务；目录配置独立，后台使用 IAM 受限非交互主体。
**Tech Stack:** React 19 / TypeScript / Ant Design；Django 5.2 / Ninja / PostgreSQL 18 / Redis 8 / Celery。
**Spec:** `docs/superpowers/specs/2026-10-19-hr-approval-execution-design.md`

## Global Constraints

现有模块和 services 边界；新增 migration，不改历史迁移。原 OBSERVED 保持不可执行，原始实例 dict 入口保持拒绝。新 start_time 缺失不得猜测。新权限不自动授权。无全局 Beat，无飞书审批写入。保留主工作区无关改动。

## Tasks

- [x] 1. 策略与权限：integration execution models、IAM 创建受限主体服务、配置 DTO/API、预检、开启/暂停/版本/审计；配置独立于目录 authority。
- [x] 2. 可信执行：官方 adapter 获取 start_time、实例分页；带租约执行 job、API_CONFIRMED Inbox、HR/Integration 双重证据校验、到期复核和有限补漏恢复。
- [x] 3. HR 业务：独立试用状态/转正日期；复用转正调岗离职事务、权限刷新、账号撤权；异常重试与历史保持。
- [x] 4. 前端及投影：同步设置和目标映射、列表/详情执行状态与原因、重新核验、人员字段；生成契约与客户端。
- [x] 5. 验证：定向及安全回归、迁移/权限/租约/时间、端到端；专用 Compose 及启用/回退说明；最终独立审查。

## Shared interfaces (frozen for parallel implementation)

Root owns `integration/models/approval_execution.py`, exports and migrations; policy service `integration/use_cases/approval_execution_policy.py`, DTO/API, IAM provisioning, services exports, audit registration, display projection, deployment/settings and generated contracts.

`ApprovalExecutionPolicy`: config OneToOne; version positive default1; enabled false; enabled_types JSON list of the three full change type codes; started_at nullable datetime (first enable immutable); principal FK iam.User nullable; valid_until nullable datetime; scan_cursor_at/last_scan_at nullable; last_scan_error blank; created_at/updated_at. Config accessor `config.approval_execution_policy`.

`ApprovalExecutionJob`: policy FK; config FK; instance_code/approval_code strings; observation FK Inbox nullable; confirmed_event FK Inbox nullable; state string default PENDING; source_created_at/effective_at/last_checked_at/next_attempt_at/lease_until nullable; fence UUID nullable; attempt_count/round_attempt_count/enqueue_attempts positive default0; error_code blank; remote_status blank; created_at/updated_at. Unique policy+instance_code. States PENDING/RUNNING/PENDING_APPROVAL/WAITING/APPLIED/REVIEW_REQUIRED/FAILED/CANCELED/COMPENSATION_REQUIRED/BEFORE_CUTOFF.

Inbox additions: transport API_CONFIRMED; execution_job FK nullable (`related_name=confirmed_events`), execution_policy_version nullable positive int, approval_created_at nullable datetime. New transport must have all three. SDK observation constraint remains.

Root helper `execution_event_authorized(event)` in approval_execution_policy returns bool or raises PermissionDenied: only current API job/lease, policy enabled/current version, current confirmed_event, source start>=policy.started_at, app/config/company match, selected type and unexpired authority. Public wrapper `integration.services.verify_approval_execution_event(event_id)` raises PermissionDenied otherwise; HR validation uses it only for API_CONFIRMED branch, legacy branch remains unchanged.

Engine public functions in `approval_execution.py`: `queue_approval_execution_observation(event_id)`, `execute_approval_execution_job(job_id)`, `recover_approval_execution_jobs(limit=100)`, `scan_approval_execution_instances(limit=100)`. Root services wrap these; tasks add corresponding *_task and route hr-approval-execution. Observation callback root wires queue service on_commit robust. Engine may edit approval_client.py, approval_evidence.py, approval_processing.py/recovery.py, tasks.py, new use_cases/approval_execution*.py EXCEPT root policy file, and its tests. Communicate extra fields before changing shared models.

API resources root implements under `/api/v1/integrations/feishu/approval-execution`: GET `/configurations` => `{items:[config]}`; PUT `/configurations/{config_id}` input `{version,enabled,enabled_types,valid_until,idempotency_key}` => config; GET `/configurations/{config_id}/preflight` => `{can_enable,checks:[{code,label,ok,blocking,detail}]}`; POST `/instances/{instance_code}/retry` input `{idempotency_key}` => `{job_id,state}`. Config DTO `{config_id,company_name,version,enabled,enabled_types,started_at,valid_until,runtime_enabled,can_manage,last_scan_at,last_scan_error,department_mapping_count,position_mapping_count}`. Save true derives start on server; never client-supplied date. Configure capability `integration.configure_hr_approvals`, retry requires it plus existing visible approval/people intersect.

Display entry additive fields: `execution_job_id:int|null`, `execution_error:string|null`, `can_retry_execution:bool`, `execution_started_at:datetime|null`, `applied_at:datetime|null`; detail adds `execution_before`/`execution_after` safe summaries (department_name/position_name/employment_status/probation_status), optional objects. Existing erp_status enum extends BEFORE_CUTOFF/PENDING_APPROVAL; original timeline states stay literal receipts. Error text server-owned safe Chinese.

HR agent owns hr/models/people.py, migration 0020_probation_status (depends0019), schemas.py, use_cases/people_queries.py/personnel_queries.py/approval_changes.py/approval_validation.py and HR tests. `Person.probation_status` UNKNOWN/PROBATION/REGULAR default UNKNOWN; `conversion_date` nullable date read projection from authoritative applied conversion record. Do not backfill trial status from absence. API branch of validation invokes root public verifier and no longer requires directory approval_enabled/authority_mode for that branch; common evidence, actor, identity, version, company guards still hold.

Frontend agent owns web-admin features/hr (including settings new component), PeoplePage.tsx person fields if actual path, shared enumPresentation.ts and relevant tests. No generated code/routes outside owned files without messaging. Setting component can be mounted via SyncCenter tab by root; expose `ApprovalExecutionSettings({capabilities})`.

## Integration refinements

- Runtime preflight uses the full worker gate (execution flag + processing flag + HR profile), not a single boolean. HR read_enabled remains required; directory authority/writeback flags remain untouched.
- SDK commit only publishes a bounded broker task; it never executes HR work or promotes OBSERVED. Dedicated scan recovers missed dispatches.
- A paginated, approval/people-scoped execution jobs endpoint exposes first-read failures with unknown subject only to full-scope operators. Unknown creation time permits manual re-read, never permits execution before official cutoff validation.
- Broker exhaustion is terminal FAILED. Explicit semantic retry commands can reopen only transient future REVIEW_REQUIRED holds after fresh proof/current scopes and unchanged personnel versions. Business conflicts and overdue holds remain manual.
- Newly selected types reset scan cursor to immutable activation start; existing jobs deduplicate re-scan. Old start remains immutable on pause/resume.
- API_CONFIRMED current evidence may safely identify approval subject before display enrichment; config/mapping versions and company bounds are rechecked. Raw receipt timeline remains unchanged.

## Verification environment (commands)

Primary Python `D:/project/Intelligent Business Analysis Platform/apps/erp-server/.venv/Scripts/python.exe`; execute `scratch/hr-approval-execution/run.py -m pytest ...` from worktree. Isolated PG18 55541 / Redis8 55542. For parallel tests set `POSTGRES_DB` after runner? runner accepts env override `HR_EXECUTION_TEST_DB` (root adds) to derive per-agent test db. Do not use production credentials or print dotenv. Node22 and pnpm wrapper from primary toolchain. Root serializes integration tests after all migrations exist. No subagent commits or real data writes.
