# 2026-10-19 Engineering baseline 失败排查

## 范围与结论

检查最近 20 次 Actions 运行记录（38692149615 ～ 39241348794），并读取失败任务日志，按根因去重。
最新修复前运行 [39241348794](https://github.com/muchenai/MMOS2.0/actions/runs/39241348794)
同样停在计价旧断言：882 项通过、1 项失败，后端与部署步骤被跳过。
历史失败记录不会因本地修复自动变绿；需将修复提交、推送后验证新的运行。
本次不改变业务权限、计价规则或数据库模型，不修改真实业务数据。

## 根因与处理

| 根因 | 证据 | 处理 |
| --- | --- | --- |
| 需求计价已选填，前端测试仍要求空值提交失败 | `30761fa`，Fields.test.tsx | 断言空值可提交，保留四个合法选项和非法历史值校验 |
| 后端需求补全测试用空计价模拟缺失 | 本地 LEGACY/GRANULAR 回归 | 改用非法历史值模拟待补全，再清空计价提交，保留状态流转与权限检查 |
| 权限目录新增后固定总数 22 过期 | Actions 39206222299 | 检查产量操作确属手动授权且不在自动转换集合，保留数据库无自动授权断言 |
| 冷启动懒加载超过 Testing Library 默认 1 秒等待 | Actions 39207653456、39237918653 | 首次导航等待可用按钮，局部上限 5 秒，不添加固定睡眠、不延长全局超时 |
| UI 依赖卸载后仍触发延迟更新，jsdom 已销毁 | Actions 39205289003 等，useDelayState 栈 | pnpm 补丁为定时器/RAF 增加卸载清理，ESM/CJS 同步覆盖，增加真实 hook 回归 |
| 页面主题已更新，冒烟测试仍断言旧背景色 | Actions 39204039231 | 更新为现有主题色 `#f5f6f8` |
| 日期填写后日历仍打开，遮挡验收按钮 | Actions 39204039231 | 输入后按 Enter 确认，校验日期值后正常点击；不使用强制点击 |
| 已取消固定部门限制，转换测试仍以部门配置作为资格 | 本地全量 Pytest | 有无旧策略都检查显式权限的本人范围，保留转换前后等价校验 |
| 列表新增群状态，详情投影相等断言未同步 | 本地全量 Pytest | 明确断言列表专属群字段为空，继续逐字段比对其余详情 |
| 真实闭环使用旧按钮、页签、选项与字段集合 | 本地真实 PostgreSQL Playwright | 使用现有申请入口、签单页签、项目名称选项；空计价检查真实持久化，结算新增只读标记也明确校验 |
| 历史授权原因为空导致权限管理读取 500 | 真实 GRANULAR 权限页面及新增接口回归 | 仅响应 AuthorizationRecord 接受空原因；preview/save 仍要求非空原因，并验证 422 指向 reason |
| 报价修改测试给 PMO 的临时财务授权污染后续拒绝测试 | 真实 GRANULAR 全套顺序回归 | 在 finally 仅停用本测试创建的绑定，走公开预览/保存服务；不改生产权限判断 |
| 识别客户在下拉首批选项之外时仅显示内部 ID | 真实需求下架用例及前端回归 | 将已唯一匹配的标签与其 ID 配对传入选择器；清空后不保留错误标签 |
| 角色分页和人员虚拟列表依赖套件执行顺序 | 真实 GRANULAR 全套顺序回归 | 独立构造多页角色、正常翻页定位；授权人员通过真实搜索选择，不强制点击隐藏选项 |

其他历史日志包括重名项目测试夹具和旧导航权限断言，须以当前全量回归结果判断，不能仅依据历史日志重复改业务规则。

## 依赖补丁维护

`patches/@rc-component__util@1.13.0.patch` 只补充 `useDelayState` 的卸载清理。
对应回归位于 `apps/web-admin/src/test/delayed-state.test.tsx`：覆盖 timeout/RAF 取消，以及挂载期间最后一次更新正常生效。
`pnpm-workspace.yaml` 和锁文件记录补丁；Nginx Dockerfile 在依赖安装前复制 patches。
升级该依赖时，应先验证上游已实现清理，再删除补丁并保留回归测试。

## 本地复测边界

- 后端使用 `erp_server.settings.test`，指定独立基础库名派生受保护测试库，禁止指向业务库运行测试切换辅助函数。
- 不复用残留旧权限目录的测试库。首次使用独立测试库时从完整迁移图建立。
- 本地加载开发环境后，应在测试子进程移除真实 `FEISHU_*`、`TOS_*`、`ERP_*` 环境配置；不编辑 `.env`、不改变运行中服务配置。否则 HR 应用 profile 会覆盖审批测试的合成旧应用配置，产生与 CI 不同的失败。
- Playwright 项目闭环运行器创建自己的临时数据库和端口，不连接 4175 开发服务写业务数据。
- 镜像验证使用独立标签 `mmos-ci-repair-nginx:20261019` 和 `mmos-ci-repair-erp:20261019`，不替换运行中服务。

## 验证记录

| 实际命令 | 本地结果 |
| --- | --- |
| `pnpm install --frozen-lockfile` | 通过 |
| `pnpm lint`、`pnpm typecheck`、`pnpm build:web` | 通过；构建保留现有大 chunk 提示 |
| `pnpm test:web` | 83 个文件、887 项通过，无未处理异常 |
| `uv run ruff check .`、`uv run ruff format --check .`（后端目录） | 通过，762 个文件格式符合要求 |
| `uv run python manage.py check` | 通过 |
| `uv run python manage.py makemigrations --check --dry-run` | 无模型漂移 |
| `uv run pytest --reuse-db --tb=short --durations=10` | 3525 项通过、3 项跳过、2 条依赖弃用警告；43 分 36 秒，退出码 0 |
| `pnpm api-client:generate`、`pnpm contracts:check` | 通过；仅输出 schema 放宽历史空原因，生成 TypeScript 无差异 |
| `pnpm test:e2e` | 36 项通过 |
| `pnpm test:e2e:project` | LEGACY 3 + 27 项、GRANULAR 41 项，共 71 项通过，运行器退出码 0 |
| `uv run --project apps/erp-server python tests/e2e/test_runner_safety.py` | 17 项通过 |
| `docker compose -f deploy/compose/compose.yaml config --quiet` | 通过 |
| `docker build -t mmos-ci-repair-erp:20261019 apps/erp-server` | 通过 |
| `docker build -f deploy/compose/Dockerfile.nginx -t mmos-ci-repair-nginx:20261019 .` | 通过 |
| `git diff --check` | 通过 |

后端和真实 HTTP 端到端使用上文隔离测试环境。端到端使用合成身份和外部适配器测试配置，不等于真实飞书或 TOS 集成验收。
3 项跳过为原有显式启用的 HR 浏览器测试（两种权限模式）及同步中心浏览器测试；本次未运行其专用入口，不计为通过。2 条警告来自飞书 SDK 的 datetime/event-loop 弃用提示，不是测试失败。
项目端到端应串行启动整套运行器：并行独立调用虽使用不同数据库，但同模式报告目录会互相清理。
`scratch/ci-*.log` 为忽略目录中的本地证据，不提交。以上为提交前本地验证结果；远端结果需以推送修复后触发的新 CI 运行为准。
