# 字节客户报价签单审核验收记录

日期：2026-10-14。代码基于本地主目录 `main` 的 `33f04a2` 整合；初次验收记录时尚未提交、推送，后续提交前回归另行补记。

## 交付结果

- 已部署至本地 4175 开发环境，前后端继续热加载。
- 字节客户报价通过前，AIDP 项目 ID、子项目 ID 选填；确认结果必须为「已确认」，确认时间和真实签单附件必填。前后端均校验，待办入口无法绕过。
- 审核详情分为报价材料与审核区，按面板宽度调整输入布局，支持手机单列。审核后可查看当轮签单记录，图片/PDF 支持受控预览，支持格式可下载。
- 保留原数据范围、禁止自审、版本校验、退回原因和事务审计。签单上传不额外授予报价编辑权。审批模块只经 `annotation.types` 公开出口复用 DTO。
- 历史已通过报价不补造材料；审核当时策略保存在当轮报价，不随客户配置变化改写。

## 本地数据库与部署

用户明确选择「不需要备份，直接部署」，本次未新增备份。原 PostgreSQL 18 已完整执行新增 `annotation.0049_quotation_signing_review`，不改写历史迁移。

通过当前登录人的客户维护页面配置了已核实的字节客户 KH000001、KH000002；前者继续停用，后者继续在用。通用迁移不包含这些环境特定客户数据，也不依赖客户名称模糊判断。

部署前后原报价、项目及客户原字段的数据指纹一致。人员、身份映射、登录授权、用户人员关联、账号权限、GRANULAR 模式及同步配置保持一致；仅新增客户策略按授权改变。飞书审批业务处理与真实回写继续关闭。未对真实报价提交、退回、审核或上传测试材料。

后端、Worker、Beat、审批长连接已重启。Nginx 因后端容器地址更新需重新解析，经配置检查后重载恢复。前端根页面和 `/health/ready`、后端 `/health/live` 与 `/health/ready` 均返回 200。

## 最终执行结果

后端命令在 `apps/erp-server` 执行；Pytest 使用专用本地测试 PostgreSQL，不使用原业务库。浏览器运行器创建、迁移并清理其拥有的随机命名合成数据库。

| 实际命令 | 结果 |
| --- | --- |
| `uv run ruff check .` | 通过 |
| `uv run ruff format --check .` | 通过，642 个文件无需格式修改 |
| `uv run pytest tests/test_service_boundaries.py tests/test_model_ownership.py tests/test_quotation_signing.py tests/test_quotations.py tests/test_controlled_files.py tests/test_granular_retained_permissions.py tests/test_authorization_delete.py -q` | 最终 307 项通过，覆盖当前主线的授权删除回归 |
| `docker exec enterprise-erp-erp-server-1 python manage.py check` | 原库环境通过 |
| `docker exec enterprise-erp-erp-server-1 python manage.py makemigrations --check --dry-run` | 原库环境无模型漂移 |
| `docker exec enterprise-erp-erp-server-1 python manage.py migrate --check` | 原库环境无未应用迁移 |
| `docker exec enterprise-erp-erp-server-1 python manage.py showmigrations annotation` | 0049 标记已应用 |
| `pnpm api-client:generate` | 已按当前主线重新生成，保留既有授权删除等接口 |
| `pnpm contracts:check` | 通过，契约与生成客户端一致 |
| `pnpm lint` | 通过 |
| `pnpm typecheck` | 通过 |
| `pnpm test:web` | 当前主目录 65 个文件、627 项通过 |
| `pnpm build:web` | 通过；保留既有大于 500 kB 的产物体积警告，未关闭警告 |
| `pnpm test:e2e:project --mode GRANULAR quotation-workflow.spec.ts` | 最终 3 项通过 |
| `pnpm test:e2e:project --mode LEGACY quotation-workflow.spec.ts` | 最终 3 项通过 |
| `git diff --check` | 通过 |

Node 使用锁定的 22.22.2，pnpm 为 10.27.0。

## 已发现并修复的失败

1. 新字段未登记到模型归属验收的精确增量清单：登记客户与报价本次字段，保留原冻结基线和历史迁移检查。
2. 审批模块直接导入报价内部 DTO，触发服务边界测试：改经公开 `annotation.types` 导出，不放宽扫描规则。
3. Ant Design Form 的空附件值可能为 `undefined`，原上传组件读取文件名时崩溃：修复空值分支，增加真实 Form 包裹的回归。
4. 预览 OpenAPI 被默认 JSON 响应深合并：显式声明成功的四类二进制媒体，并增加契约测试。
5. 浏览器窄屏检查最初错误地依赖 fieldset 的计算 CSS 文本，随后又测到了 Select 内部输入框：改为完整控件的几何校验，确保确认时间换行且与选择框同宽；最终新旧模式均通过。未删除上传、审核、权限或响应断言。

首次隔离工作区后端全量 `uv run pytest -q` 以三项失败结束：两项模型字段清单、一项模块边界。上述问题均已修复并纳入最终 307 项复测；修复后未再次完整重跑所有后端用例，因此本报告不声称「后端全量全绿」。另有一次容器检查误用不存在的 `uv` 失败，随后改用容器实际提供的 `python`，以上原库检查均完成。

## 边界和保留事项

- 合成浏览器测试经过真实 HTTP、上传文件、数据库事务、受控文件存储及权限校验，不是仅前端 mock；测试存储不代表真实 TOS 外部服务已验收。本次未在真实报价上传文件。
- 未重跑整个项目所有 Playwright 场景，以上端到端范围为报价工作流三项，新旧权限模式均覆盖。
- 无关的五份 MMOS2 未跟踪计划文件保持原样，不混入本次交付。
- 没有提交、推送或变更远端分支；没有开启飞书审批业务处理或回写。

## 页面验收截图

以下使用独立数据库内的合成报价，不是真实业务审核记录。

![报价审核桌面布局](../../../tests/e2e/test-results/project-GRANULAR/quotation-ui/signing-review-desktop.png)

![报价审核移动布局](../../../tests/e2e/test-results/project-GRANULAR/quotation-ui/signing-review-mobile.png)

操作说明见 [报价审核签单要求](../../runbooks/quotation-signing-review.md)。截图属于本地忽略的测试产物，提交代码不包含这些产物。

## 后续提交前回归

报价签单审核与项目主库签单展示一并提交前，已在主目录重新执行后端全量：`uv run pytest --tb=short`，结果为 2,684 项通过、3 项跳过，无失败。前端 `pnpm verify:frontend`、契约与原库迁移检查均通过。该结果补充上文初次验收时未重跑后端全量的边界，不改写初次执行记录。详情见 [项目签单展示验收记录](2026-10-14-project-signing-display.md)。
