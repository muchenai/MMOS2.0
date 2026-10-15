# 项目主库签单信息展示验收记录

日期：2026-10-14。本次是报价签单审核的只读展示扩展。下文先记录实施验收时的状态，后续提交前回归另行补记。

## 已实现

1. 项目列表新增「签单情况」及确认时间，入口直达项目详情签单栏目；列配置支持保留旧选择及后续手动隐藏。
2. 「客户侧标识」扩展为「客户标识与签单」，展示五个实际字段，保留其他未接入占位；桌面双列、手机单列，不新增内层卡片。
3. 只读展示最近一次 SUCCEEDED 报价的同轮快照。新草稿/待审不覆盖旧材料，显示来源轮次及当前报价状态；历史缺失与明确无需签单分开。
4. 精确历史链接核对 quote_id 与 project_id；详情没有编辑/审核按钮。附件使用原有鉴权预览、下载接口。
5. 签单读取本身校验项目和报价查看范围的交集。改派后失去项目范围的写响应不携带签单摘要；权限事件立即清除前端旧资料。
6. 后端两次批量 DISTINCT ON 查询分别读取最新报价及最近成功报价，关联附件预加载；查询次数不随分页项目行数线性增加。

## 验证

所有测试写入均在专用测试库或运行器创建的随机合成库，未使用真实业务库进行测试写入。

| 命令 | 实际结果 |
| --- | --- |
| `uv run ruff check .` | 通过 |
| `uv run ruff format --check .` | 通过，644 个文件 |
| `uv run pytest tests/test_project_signing.py tests/test_project_list_performance.py tests/test_project_v1.py tests/test_project_status.py tests/test_granular_project_operations.py tests/test_quotation_signing.py tests/test_quotations.py tests/test_service_boundaries.py -q --tb=short` | 主目录 209 项通过 |
| `pnpm api-client:generate` | 基于当前主线重新生成；未覆盖已有授权删除契约 |
| `pnpm contracts:check` | 通过 |
| `pnpm lint` | 通过 |
| `pnpm typecheck` | 修正新增测试中误用的 RTL 选项后通过，未关闭类型检查 |
| `pnpm test:web` | 主目录 66 个文件、638 项通过 |
| `pnpm build:web` | 通过，仍有既有大产物体积警告 |
| `pnpm test:e2e:project --mode GRANULAR quotation-workflow.spec.ts` | 主目录 3 项通过，包括主库签单跳转、五字段、文件与精确历史轮次 |
| `pnpm test:e2e:project --mode LEGACY quotation-workflow.spec.ts` | 首次 2 项通过、1 项因 ECONNRESET 失败；不改业务代码、不启用自动重试，在独立新库重跑同一命令后 3 项通过（45.0 秒） |
| `git diff --check` | 通过 |

新增投影测试先确认缺失字段导致失败；改派后签单越权响应也先复现，再补两层权限检查，最终相关回归通过。审查指出的首次待审提示已补齐。没有删除测试、自动重试审核请求或扩大业务权限。

## 本地状态和边界

- 代码已同步到当前本地主目录，4175 前端和 Django 开发后端继续热加载。本轮没有数据库结构变更，不需要新增迁移。
- 已在当前登录人的真实项目 `/projects/8/signing` 只读核对五字段、确认结果、确认时间及凭证链接；未触发审核、修改、上传或发起验收。
- 原库的 Django system check、模型漂移及未应用迁移检查通过，live / ready 和 4175 ready 返回 200。
- 复用上一轮部署指纹校验时出现报价指纹不一致；只读核对发现报价 #9 在北京时间 14:34:34 有账号 #1 的 APPROVE 事件，早于本轮展示改造。旧指纹不能作为本轮不变证明，不覆盖基线、不回滚该业务变更。
- 没有宣称原库所有记录与旧部署时相同。本轮实施只做代码和契约修改，没有业务数据写入；没有改动权限模式、飞书审批处理或真实写回开关。
- 未重新执行全部后端或全部项目 E2E；通过范围仅为上表。真实 TOS 不作本轮新增验收声明。
- 上一轮报价签单未提交改动及五份无关 MMOS2 计划文件继续保留。

## 合成数据截图

![项目签单信息桌面布局](../../../tests/e2e/test-results/project-GRANULAR/quotation-ui/project-signing-desktop.png)

![项目签单信息移动布局](../../../tests/e2e/test-results/project-GRANULAR/quotation-ui/project-signing-mobile.png)

截图为本地忽略的测试产物，不进入 Git。操作方式见 [签单说明](../../runbooks/quotation-signing-review.md)。

## 提交前补充回归

用户随后明确要求提交推送。以下检查在本地主目录当前代码上重新执行，测试仍使用专用测试环境，不使用原业务库做测试写入：

| 命令 | 结果 |
| --- | --- |
| `uv run ruff check .`、`uv run ruff format --check .` | 通过，644 个文件格式检查通过 |
| `uv run pytest --tb=short` | 后端全量 2,684 项通过、3 项跳过，无失败；耗时 33 分 03 秒。飞书 SDK 有两条弃用警告，未关闭警告 |
| `pnpm verify:frontend` | lint、typecheck、66 个文件共 638 项 Vitest 及构建通过；保留既有大产物警告 |
| `pnpm contracts:check` | OpenAPI 与生成客户端一致 |
| 容器内 `python manage.py check`、`makemigrations --check --dry-run`、`migrate --check` | 全部通过，无模型漂移、无未应用迁移 |

本次明确排除五份无关的 MMOS2 未跟踪计划，不将跳过测试记为通过；端到端验证沿用前文已完成的两种权限模式报价工作流，提交前未再次运行。
