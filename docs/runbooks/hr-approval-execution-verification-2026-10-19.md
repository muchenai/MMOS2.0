# 人事审批自动生效开发验收（2026-10-19）

分支：`codex/hr-approval-auto-effect-20261019`。基线：`f71b644`。本记录是隔离开发验收，真实运行环境尚未更新或开启。

## 已完成验证

- 最终后端受影响模块：**571 passed / 3 skipped**，292.86 秒。覆盖 HR、审批接收/执行/展示、同步配置及映射、任职接口、细粒度权限与权限清单。跳过项为需独立启用的浏览器桥接测试。
- 前端全量 Vitest：**84 个文件、907 项测试全部通过**，477.68 秒。
- 独立真实 HTTP / Django Session / CSRF 浏览器验收：**1 Pytest 桥接通过，3 条 Chromium 流程通过**。包含配置与映射、开启/暂停/恢复、转正及调岗生效、未来离职到期、旧 Session 撤权、重复投递及范围拒绝。
- Ruff 全量检查及格式检查通过；Django check 无问题；makemigrations 漂移检查无变化。
- ESLint、TypeScript、生产构建通过；OpenAPI 快照和生成客户端一致。构建保留现有公共 UI 包体积提示，无构建错误。
- 专用 Compose 通过配置校验，执行 scheduler 仅包含新实例扫描和执行任务恢复。独立代码审查的问题已修复并关闭。
- 已查看稳定状态的配置、人员、调岗和手机端离职截图；手机端实际内容宽度不超过 390px。

## 测试证据

工作区忽略目录 `scratch/hr-approval-execution/`：

- `backend-final.xml`、`backend-final.log`：最终后端受影响模块门禁。
- `real-http-browser.xml`：真实 HTTP 桥接与三个浏览器阶段。
- `contracts-final.log`、`build-final.log`：契约及生产构建。
- `vitest-changed.log`：最终前端全量运行，84 个文件全部通过（日志文件名沿用启动时命名）。
- `settings-desktop.png`、`person-desktop.png`、`transfer-desktop.png`、`resignation-mobile.png`：稳定页面截图。

浏览器使用独立随机 PostgreSQL 18 测试库与合成身份，飞书 HTTP 为协议替身，队列调用在服务边界执行，离职到期仅推进测试时钟。未调用真实飞书或修改真实人事资料。

本次后端最终门禁以受影响模块为范围；全仓探索测试曾在最终代码稳定前运行，未作为全仓通过的证据。探索发现的过期计价断言、权限清单断言和复用数据库缺少迁移权限的夹具问题已修正，相关回归 **81/81 通过**；未改变计价或旧授权业务规则。

## 发布前后

按[启用手册](hr-approval-execution.md)完成备份、合并、完整迁移和镜像/前端/专用进程更新，再预检并显式记录首次启用起点。上线后还需使用真实 HR 应用的一条新审批验证实际权限与后台执行；启用前历史不会补放。

## 2026-10-20 主线合并验证

合入主线 `9a0db13` 的人员账号关联及工程修复，同时保留本次审批自动生效功能。新增 integration `0026_merge_hr_execution_person_links` 汇合两条迁移分支；完整迁移图检查无漂移。账号关联与审批执行的交叉代码经独立审查，无未处理的 P1/P2。

- 隔离 PostgreSQL 18 与 Redis 后执行全仓 **3863 项**后端用例：初次 **3855 passed / 4 skipped / 4 failed**。四个失败分别为人员验收测试的三处固定端口断言和一处跨模块内部 schema 引用。
- 修复后运行人员 API、完整生命周期验收、环境保护及架构边界回归，**92 passed**，120.27 秒。逐项核对 JUnit，四个失败均被本次通过的用例覆盖；没有遗留失败。独立人员验收脚本仍保留原有严格环境保护。
- 合并后的前端全量 **87 个文件、947 项测试通过**，486.92 秒；ESLint、TypeScript、生产构建及 OpenAPI/客户端一致性检查通过。
- 真实 HTTP 的配置启用、转正调岗及未来离职三个 Chromium 阶段全部通过，Pytest 桥接通过；未调用真实飞书或修改业务人员。
- Ruff 及格式检查、Django check、迁移漂移检查、专用人事任务 Compose 校验通过。

证据位于忽略目录 `scratch/hr-approval-execution/`：`integrated-backend-all.xml` 保留首次全仓结果，`integration-gate-final.xml` 为修复后的 92 项回归；`integrated-frontend.log`、`integrated-browser.log`、`real-http-browser.xml`、`integrated-contracts.log`、`integrated-build.log` 分别记录前端、浏览器、契约及构建。并行后端使用互相独立的数据库及 Redis 分区，原始失败记录未覆盖。本次仅完成代码验证与 Git 集成，运行环境升级与真实自动生效仍按启用手册单独进行。
