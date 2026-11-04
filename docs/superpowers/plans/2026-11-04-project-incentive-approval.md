# 项目专项激励审批接入 Implementation Plan

> For agentic workers: use subagent-driven-development. Work only on the incentive scope; do not commit, migrate a business database, enable production subscriptions, or modify pre-existing customer-rule edits.

**Goal:** 飞书“项目专项激励方案审批”最终通过后，将方案和三类附件归档到对应项目，提供受控查看、异常关联和重试。

**Architecture:** integration 拥有固定项目应用的来源配置、可信事件、有限重试任务、外部读取及附件存储；annotation 拥有项目方案归属、版本与权限化查询，通过公开 services 接收已核验来源。前端复用项目文档和项目配置入口。默认关闭，不影响 HR/财务审批处理。

**Tech Stack:** Existing React 19/Ant Design, Django/Ninja/ORM, PostgreSQL 18, Celery, Django Storage.

**Spec:** 本会话用户已确认的接入方案；既有边界见 docs/runbooks/project-incentive-integration.md。

## Confirmed source

Native definition: `3F3054C4-7F77-4C43-BA19-7D9C83726514`.

| Logical field | Widget ID | Type | Required |
|---|---|---|---|
| project_name | widget17707719352180001 | input | yes |
| execution_date | widget17707719524170001 | date | yes |
| rules | widget17707145473960001 | attachmentV2 | yes |
| financial | widget17707146027640001 | attachmentV2 | yes |
| supplemental | widget17907533177550001 | attachmentV2 | no |

Definition and a real instance were subsequently read with the runtime project application. The supplied link resolves to approval serial 202611040161, currently PENDING. Both required attachment groups were successfully downloaded through the new adapter. Approved-instance publication remains a live acceptance prerequisite; pending-instance reads do not prove the approved synchronization flow.

## Global constraints and decisions

- Source identity includes company, tenant, app, definition and instance. Exact-name matching uses existing project name normalization; never fuzzy match or match using a person's name. Pin project ID after association; retain source name and revisions.
- Project currently lacks an independent company field. Do not infer company from current PM or silently add company ownership. Automatic/manual association must require the configured company to be the sole active company; otherwise report a clear association-scope exception pending an explicit project ownership design.
- Multiple approved instances remain separate plans. Dates never mutate project startup dates. Source state changes retain history and disable unavailable source material rather than calculating payments or deleting records.
- Three attachment groups; financial and generic supplemental files require sensitive permission. No public signed URLs. Recheck permissions on download; configuration/tenant changes invalidate stale work.
- All new permissions are explicit/manual-only; no automatic expansion of PM/PMO grants. Configuration, retry, association, normal view and sensitive file view are separate operations.
- Event receipt and scheduled recovery do not depend on web requests. Retries/leases/generation checks must be bounded and durable; source reads and file I/O stay outside DB locks. Unknown/failed source must preserve prior facts and show failure.
- Initial activation starts from an explicit timestamp; historical backfill uses a reviewed date-range preview and explicit confirmation, not automatic full-history imports.

## Tasks

- [x] 1. Define domain records and permission-scoped public services, DTO/routes, manual association and regression tests. Files: annotation/models/project_incentives.py, annotation/use_cases/project_incentives.py, annotation/project_incentive_api.py, annotation/services.py, annotation/api.py, IAM catalog/conversion plus new migrations.
- [x] 2. Implement project-app integration config, trusted listener, verified instance/attachment adapter, durable jobs/recovery/polling, controlled downloads and tests. Files: integration/project_incentive_api.py, integration/models/project_incentives.py, integration/feishu/project_incentive_*.py, integration/use_cases/project_incentive_*.py, integration/services.py, tasks.py, management command, settings and new migrations.
- [x] 3. Generate OpenAPI/client; implement project document plan list/detail and project configuration exception/retry controls with permission loss handling. Preserve existing document editing. Add scoped frontend tests.
- [x] 4. Verify PostgreSQL-isolated regressions, check/drift/Ruff, frontend lint/typecheck/tests and real browser with synthetic HTTP. Review security and idempotency. Record live-integration limitations and keep runtime disabled.

## Cross-module contract

- Integration model `ProjectIncentiveSource`: config identity and current generation. Annotation may read this model, never write it.
- Integration owns attachment bytes and rows; annotation consumes safe metadata through public integration services. Storage paths or signed URLs are never serialized to clients.
- Annotation public writer `apply_project_incentive_source(source_id, generation, instance_code, values)` accepts only revalidated current source identity and server-owned normalized values; no HTTP route accepts this payload. Values include source status, source digest, serial number, source project name, execution date, approved timestamp and applicant label. Attachment groups are handled by integration.
- Annotation public query `project_incentive_plans(actor, project_id, offset=0, limit=20)` and detail `project_incentive_plan_detail(actor, plan_id)`; public association command is versioned/idempotent and audited.
- Annotation public `authorize_project_incentive_attachment(actor, plan_id, sensitive=False)` returns trusted source/instance identity after project/view/sensitive checks for integration download and metadata services.
- Integration APIs mount under `/api/v1/integrations/project-incentives/`; annotation under `/api/v1/annotation-projects/` with `projects/{project_id}/incentive-plans` and `incentive-plans/{plan_id}`. Implementers must publish precise DTO shapes before frontend starts.

## Verification ledger

Development and local scoped verification complete. Backend 70, frontend 84, browser 3 and verification-tool 67 tests passed; static checks, build, Django check, migration drift check and API generation passed. See docs/superpowers/reports/2026-11-04-project-incentive-approval.md. Existing unrelated customer changes remain uncommitted. Real sample remains PENDING; approved-instance live acceptance and deployment are outstanding, with runtime disabled.
