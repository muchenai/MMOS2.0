# MMOS2.0 项目级原则与量化成功标尺

> 覆盖范围：MMOS2.0 仓库（React 19 + TypeScript + Vite + Ant Design / Python 3.13 + Django 5.2 LTS + Django Ninja / PostgreSQL 18 + Redis + Celery）。
> 本文与根目录 [AGENTS.md](../AGENTS.md) 及 [新功能约束](engineering/2026-12-22-new-feature-guardrails.md) 配套使用，作为长期架构取舍与工程质量度量的唯一锚点。

## 一、Design Principles（架构与领域长期取舍原则）

1. **严格领域模块边界（禁止跨模块直写 Model）**
   - 9 个固定运行时模块位于 `apps/erp-server/src/modules/`：`iam`、`organization`、`hr`、`annotation`、`payroll`、`approval`、`integration`、`audit`、`assistant`。新增模块必须先证明无法并入现有职责。
   - 任何跨模块写操作必须调用目标模块 `services.py` 的公开服务，严禁直接保存对方 Model、导入对方 `use_cases`/`dispatcher`/外部适配器内部实现，或绕过 `approval` 抢占领域业务状态。
   - 静态守门：`scripts/static_checks.py`（`check_service_boundaries`）对全部运行时模块执行 AST 边界扫描。

2. **契约先行，生成代码与 OpenAPI 强一致**
   - Django Ninja 是所挂载业务 API 的契约来源。生成物、独立视图与兼容性按 [契约说明](../contracts/openapi/README.md) 验证。
   - 前端业务请求经 `apps/web-admin/src/shared/api` 调用生成客户端。ESLint 拦截指定范围的直接请求。受控静态资源例外见 [新功能约束](engineering/2026-12-22-new-feature-guardrails.md#4-前端只用生成的-api-client)。

3. **身份、权限与数据范围全链路校验（拒绝假安全）**
   - 普通角色权限必须贯穿菜单、路由、API、服务、数据范围与字段/附件，分别验证合法可用、无权拒绝与越权不可读写；严禁用超级管理员账号、按钮隐藏或 Mock 接口替代真实权限验证。
   - 飞书首次登录仅允许按允许租户内已预开通的员工编号匹配，禁止按姓名/邮箱自动兜底或抢占已有绑定；长期令牌不得存入 `localStorage`。
   - 新代码一律采用 GRANULAR 权限判断，严禁新增 LEGACY 分支、业务层 Django `has_perm` 或前端 `permissions_mode` 判断（由 `scripts/static_checks.py` 与 `scripts/legacy_retirement_baseline.json` 棘轮门禁守护）。

4. **数据库迁移可演进、不可逆改历史**
   - 所有数据库结构变更必须通过 Django Migration；已应用 Migration 严禁改写。
   - 模型归属搬迁保留原 `db_table`，仅以新增 state-only migration 调整归属并保留 `ContentType/Permission` 的 ID 与关联；严禁删表重建、执行 `remove_stale_contenttypes` 或误用 `docker compose down -v` 删除本地数据卷。

5. **外部集成异步解耦、敏感数据零入日志**
   - 外部适配归 `integration`。提交触发的异步投递按 [异步任务规则](standards/backend/development.md#8-异步任务与外部集成) 执行，通知失败不能改判 ERP 事务。文件通过 Django Storage 访问，受控上传按 [ADR-0006](adr/0006-controlled-commercial-files.md) 在短事务外保存并复核。
   - 日志严禁记录 Session、Token、密码、工资明细、身份证件或完整简历正文。

6. **优先复用与防重复建模**
   - 遵循 [新功能约束](engineering/2026-12-22-new-feature-guardrails.md)：不再新建只有 `status` + JSON 的骨架表；通知、后台作业与命令幂等回执优先复用现有设施；同一业务事实新增读取方时直接调用拥有方公开服务。

## 二、Project Goals（可量化成功标尺）

| 维度 | 量化成功标尺（Target） | 当前检测抓手 / 落地位置 |
|---|---|---|
| **1. 工程基线 CI 全绿** | 当前事件和路径要求的检查 100% 通过，按全范围运行另核系统回归。汇总成功不表示所有作业都执行 | [工作流](../.github/workflows/baseline.yml)、[CI 运行手册](runbooks/ci-pipeline.md) |
| **2. PR 一次通过率与返工控制** | 保留一次通过率 ≥85%、同一问题返工 ≤2 轮的治理目标。超出时升级分析根因 | 团队周期复盘。统计口径、周期和数据待核，工作流未将其设为单个 PR 的审批门槛 |
| **3. 规则文件防膨胀** | 根 `AGENTS.md` 目标控制在 **≤10 KB**（警戒线 ≤14 KB，CI 硬红线 **≤16384 B / 16 KB**），且其引用的仓内 `docs/*.md` 单行 Markdown/行内/纯文本指针全部真实存在 | `scripts/static_checks.py`（`check_agents_doc`），已接入 `baseline.yml` 的 `changes`（全 PR 必跑）与 `frontend-static` |
| **4. 静态防削弱与依赖洁净** | 仅允许 `pnpm-lock.yaml` 与 `apps/erp-server/uv.lock`，严禁出现其他路径或竞争锁文件（如 `package-lock.json` / `yarn.lock` / `pdm.lock` 等）；严禁放宽 Ruff 历史迁移豁免、缩减 `scripts/static_checks.py` 扫描范围或调高 LEGACY 退役基线 | 锁文件由 `changes` 基础检查覆盖。旧权限计数由完整静态检查执行，CI 在 `frontend-static` 运行。审查还需检查基线文件及逐处新增，净计数不能证明没有新增 |
| **5. 后端测试耗时治理（长期）** | 持续治理慢测与低质测试，压缩 `.github/workflows/baseline.yml` 中 `backend` job（当前 `timeout-minutes: 120`）的双阶段 `pytest -n 8` 墙钟耗时 | `Backend test timings` 榜单、[CI 运行手册](runbooks/ci-pipeline.md)、[测试耗时规划](runbooks/test-gate.md) |
