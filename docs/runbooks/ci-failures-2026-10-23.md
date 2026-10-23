# 2026-10-23 Engineering baseline 核查

## 范围与结论

- 核对最近 12 次 `main` 的 GitHub Actions 运行（#84～#95），读取 job/step 状态及可用的失败日志；对没有执行步骤的运行另读 check annotations。
- 当前核查提交：`fcf8be4846212a6daade17cee685ea0c7ad6ec20`。
- 最近 5 次运行未启动任何检查，不能将其解释为当前代码测试失败，也不能据此声明当前代码已通过远端 CI。

| 运行 | 提交 | 已确认的失败原因 |
| --- | --- | --- |
| [#95](https://github.com/muchenai/MMOS2.0/actions/runs/39930959886) | `fcf8be4` | 账单/额度限制，0 个执行步骤 |
| [#94](https://github.com/muchenai/MMOS2.0/actions/runs/39920739068) | `e462b0f` | 同上 |
| [#93](https://github.com/muchenai/MMOS2.0/actions/runs/39918564477) | `26123c8` | 同上 |
| [#92](https://github.com/muchenai/MMOS2.0/actions/runs/39914940008) | `9847100` | 同上 |
| [#91](https://github.com/muchenai/MMOS2.0/actions/runs/39898396204) | `9c2d669` | 同上 |
| [#90](https://github.com/muchenai/MMOS2.0/actions/runs/39891179851) | `7e234e4` | 两项后端测试失败；报告上传存储配额耗尽 |
| [#89](https://github.com/muchenai/MMOS2.0/actions/runs/39889763156) | `638c698` | 同上 |
| [#88](https://github.com/muchenai/MMOS2.0/actions/runs/39768549034) | `643354d` | 同上 |
| [#87](https://github.com/muchenai/MMOS2.0/actions/runs/39764896902) | `1ba8e28` | 客户模型字段快照测试失败；报告上传存储配额耗尽 |
| [#86](https://github.com/muchenai/MMOS2.0/actions/runs/39763234099) | `1cf0ecf` | 同上 |
| [#85](https://github.com/muchenai/MMOS2.0/actions/runs/39761926646) | `8606b89` | 前后端检查通过；报告上传因存储配额耗尽失败，后续检查被跳过 |
| [#84](https://github.com/muchenai/MMOS2.0/actions/runs/39757911494) | `131ab98` | 同上 |

## 根因与处理

### 1. GitHub 未允许启动 runner

#91～#95 的 failure annotation 均提示最近账户付款失败或需要提高 spending limit，要求核查 Billing & plans。此提示没有区分付款失败与额度不足，不能擅自断定具体是哪一种。

需要组织管理员检查付款状态、Actions 预算/支出上限及可用额度。本次没有修改账单、付费设置、runner 配置或触发重跑。

### 2. 两项旧测试失败已由主线后续提交修正

- `test_output_configuration_validates_source_and_version`：旧 mock 返回空表头，却期望保存成功。`9847100` 已使用有效表头，并新增缺少必要表头时拒绝保存且保留原配置的断言。
- `test_owned_model_preserves_storage_contract[Customer]`：客户新增的全称、纳税人识别号、账期字段没有加入已批准的增量字段集合。`795004a` 已登记这些字段，并补充与新增迁移逐字段对照的测试；原字段和历史迁移约束仍保留。

这两项修复均已包含在核查提交中，本次没有重复改业务逻辑、测试断言或迁移。

### 3. 诊断报告上传不应阻断质量检查

原 workflow 把后端耗时报告上传放在契约、镜像和浏览器检查之前；上传存储配额耗尽后，后续步骤全部被跳过，即便前后端测试已通过。

本次仅调整 `.github/workflows/baseline.yml`：

- 仅诊断报告上传步骤设置 `continue-on-error: true`，测试步骤本身仍必须成功。
- 上传失败后明确输出 warning，保留失败可见性和原 pytest 日志。
- 新报告保留 7 天；不删除现有远端文件，不清空已有配额。
- 所有静态检查、测试、契约、镜像和端到端检查保持原命令、原失败策略。

参考：[GitHub 工作流步骤错误处理](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idstepscontinue-on-error)、[官方上传 Action 的保留时间配置](https://github.com/actions/upload-artifact#retention-period)。

## 本地验证

- 独立 PostgreSQL 18 临时容器和独立测试库，不连接业务库；测试期间禁用真实 Redis/外部任务队列。
- `test_project_notifications.py`、`test_model_ownership.py`、`test_customer_details.py`：158 项通过，46.27 秒。
- `pnpm verify:static`：通过。
- `pnpm verify:test-tools`：21 项通过。
- `python manage.py check`：通过。
- `python manage.py makemigrations --check --dry-run`：无漂移。
- `actionlint 1.7.12`：workflow 语法和表达式检查通过。工具来自官方 release，下载 SHA-256 与发布信息一致。
- `git diff --check`：通过。

## 尚未完成的外部验证

本次是本地修复与定向回归，不是全量远端 CI 通过。以上记录对应提交发布前的排查时点；后续用户已授权提交、推送并合并远端 main，未授权部署局域网服务。账单限制解除、修复发布后，需重新执行完整 workflow 并核验具体提交；报告上传是否恢复仍取决于组织存储额度。旧失败运行不会因本地修改自动变绿。
