# 项目管理 V1.0 本地验收记录

验收日期：2026-09-17。开发分支：`codex/project-management-v1`。

## 结果与范围

已实现人员/身份关联、客户前缀、需求登记、直接创建并指派 PM、项目资料、两级父子关系、权限转移、受限作废、申请快照及历史。没有引入立项审批或 PM 接单。

测试运行于 Windows、本地 PostgreSQL 18。真实浏览器验收使用真实 Django 接口和数据库，但飞书身份为离线合成测试身份，不代表真实 OAuth 联调。运行说明见 [项目管理操作与升级说明](project-management-v1.md)。

## 实际执行证据

| 命令 | 结果 |
| --- | --- |
| `pnpm install --frozen-lockfile` | 成功，未更新锁文件 |
| 后端目录 `uv sync --locked --dev` | 成功 |
| `pnpm verify:frontend` | ESLint、TypeScript、Vitest 29/29、Vite build 通过；无超限包体警告 |
| `pnpm verify:backend` | Ruff check、format check、Django check、迁移漂移检查通过；Pytest 276/276，98.03 秒 |
| `pnpm api-client:generate` | OpenAPI 和 TypeScript Client 生成成功 |
| `pnpm contracts:check` | 通过；重新生成后契约及客户端无差异 |
| `docker compose -f deploy/compose/compose.yaml config --quiet` | 通过 |
| `docker compose -f deploy/compose/compose.yaml build erp-server nginx` | 两个主要镜像构建成功，未执行 up/restart |
| `pnpm test:e2e:project` | 控制者独立复跑 2/2 通过，24.3 秒；完整迁移图在新建的隔离数据库执行 |
| `pnpm test:e2e` | 控制者独立复跑 5/5 通过，8.7 秒 |
| `uv run --project apps/erp-server python tests/e2e/test_runner_safety.py` | 3/3 通过，验证外部部署拒绝、远程库拒绝和已有库保护 |
| 后端目录 `uv run python manage.py project_v1_preflight` | 原库只读结果为 `schema_ready: false, issues: []`，尚未升级 |

原 Smoke 存在 `NO_COLOR` / `FORCE_COLOR` 环境变量冲突提示，不影响断言；不将此描述为无警告。新增真实 E2E 单独规范颜色环境，无此提示。旧 Smoke 的已授权布局测试曾因缺少新的 capabilities 模拟响应而 4/5 通过，补齐最小模拟权限响应后 5/5 通过；真实项目 E2E 不模拟业务 API。

## 重点行为

- 同一需求创建父、子项目，编号不同且直接待试标。
- 普通 PM 通过真实表单修改三个开放字段；修改项目名称及缺少 CSRF 的请求均被拒绝。
- 子项目 PM 可见父项目编号和名称，访问父项目详情和历史被拒绝，无父子权限继承。
- PMO 改派后旧 PM 请求详情和历史立即被拒绝，新 PM 可深链接并刷新查看。
- PMO 作废后编号、申请快照、初始状态、改派原因和作废原因保留；界面不再提供编辑和改派。
- 清除真实测试 Session 后，API 返回 401，页面清除项目内容并回到登录状态。
- Pytest 覆盖并发编号、幂等提交、事务回滚、版本冲突、层级约束、作废约束、身份绑定及历史迁移兼容。

## 数据与外部环境边界

每次真实 E2E 创建独立 `erp_e2e_<UUID>` 数据库，拒绝同名已存在库，只清理本次拥有的库。控制者本次库 `erp_e2e_b11fa95865b746c8b5c686f6f7ae2e7b` 已删除并查询确认不存在。合成 Session 文件位于忽略的临时目录，运行结束删除；不提交凭据、会话或网络 trace。

原 `enterprise_erp` 数据库未执行 V1 Migration，没有清库或改写业务数据。现有服务未切换。飞书审批回调继续隔离并返回 503。

尚未执行：真实飞书 OAuth/TOS 联调、原库升级、生产部署、远程 GitHub Actions、Linux 进程中断故障注入。CI 已加入验收命令，但配置存在不等于远程执行通过。

## 本次实现中的取舍

- 编号按现有上海业务时区生成；若实际业务改用其他时区，需要显式调整配置并保留旧编号。
- 本次不部署、不合并、不升级原库；因此新功能还需要发布窗口及权限初始化后才进入现有运行环境。
- 自定义拆分角色仅有身份关联权限、没有人员查询权限时使用精确人员 ID；标准人员管理员仍可搜索选择。这样不扩大查询权限，但拆分角色的操作便利性较低。
