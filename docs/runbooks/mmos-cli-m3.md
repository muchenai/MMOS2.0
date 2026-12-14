# MMOS CLI M3 使用与验收

2026-11-13 工作区实施状态，Task1–5 已提交，最终财务计划读取与并发验证修复已提交至 `fe55d6a5`。完整 M3 分支独立 Standards / Spec 审阅通过，未关闭发现为零。CLI 接入、Session 确认页和隔离自动化已有本地证据。共享服务部署、用户本人操作与测试员人工验收均待完成。远端 CI 尚未运行。

## 此工作区的隔离启动

当前 M3 代码位于 `C:/Users/Administrator/.codex/worktrees/53db/MMOS`。`D:/MMOS` 运行的是旧服务，不能用于这轮验收。以下是供用户本人执行的本地启动步骤，本轮未启动这些人工服务。现有隔离 PostgreSQL 端口 55438、Redis 端口 56389，依赖版本及连接由 `.superpowers/sdd/test-env.ps1` 提供。

在 PowerShell 终端 A 中执行。新建专用空库，随后完整迁移。若库已存在，先核对它属于本次人工验收，再跳过建库步骤。

```powershell
Set-Location C:/Users/Administrator/.codex/worktrees/53db/MMOS
. .superpowers/sdd/test-env.ps1
$env:DJANGO_SETTINGS_MODULE='erp_server.settings.local'
$env:POSTGRES_DB='mmos_cli_m3_manual_20261113'
C:/mmos-cli-venv/Scripts/python.exe -c "import os, psycopg; c=psycopg.connect(host=os.environ['POSTGRES_HOST'], port=os.environ['POSTGRES_PORT'], dbname='postgres', user=os.environ['POSTGRES_USER'], password=os.environ['POSTGRES_PASSWORD'], autocommit=True); c.execute('CREATE DATABASE mmos_cli_m3_manual_20261113'); c.close()"
$env:DJANGO_DEBUG='true'
$env:DJANGO_ALLOWED_HOSTS='localhost,127.0.0.1'
$env:DJANGO_CSRF_TRUSTED_ORIGINS='http://localhost:48175'
$env:DJANGO_SESSION_COOKIE_SECURE='false'
$env:MMOS_CLI_INSTANCE_ID='mmos-m3-manual-20261113'
$env:FEISHU_REDIRECT_URI='http://localhost:48175/api/v1/iam/feishu/callback'
C:/mmos-cli-venv/Scripts/python.exe apps/erp-server/manage.py migrate --noinput
```

真实本人登录还需要在此终端或 IDE 安全环境配置 `FEISHU_SSO_ENABLED=true`、`FEISHU_CLIENT_ID`、`FEISHU_CLIENT_SECRET`、`FEISHU_ALLOWED_TENANT_KEYS`、`FEISHU_OAUTH_SCOPES=contact:user.employee_id:readonly`。飞书应用安全设置须登记完全一致的 `http://localhost:48175/api/v1/iam/feishu/callback`，应用范围覆盖本人，并具备本人通讯录工号、状态字段读取权限。密钥通过本地安全配置注入，避免写进命令历史。直接 Django 不自动加载根目录 .env。完整说明见 [飞书 SSO](feishu-sso.md)。

空库需由用户在同一终端预开通本人已核实的允许租户/员工编号，使用现有命令 `C:/mmos-cli-venv/Scripts/python.exe apps/erp-server/manage.py provision_sso_access --tenant-key TENANT_KEY --employee-no EMPLOYEE_NO --display-name DISPLAY_NAME --administrator`。首次真实飞书登录后，在隔离页面维护本人的有效内部人员、员工编号与身份关联、所需业务权限及测试客户/需求，按 [项目管理 V1](project-management-v1.md) 的账号开通与人员关联步骤操作。这里的 administrator 仅用于此新建隔离库的本人初始化。当前未提供真实验收应用凭证及本人身份，真实 SSO 与人工业务数据准备仍待用户完成。

终端 A 保持上述环境并启动后端，终端 B 启动前端。

```powershell
# 终端 A
C:/mmos-cli-venv/Scripts/python.exe apps/erp-server/manage.py runserver 127.0.0.1:48180 --noreload
```

```powershell
# 终端 B
Set-Location C:/Users/Administrator/.codex/worktrees/53db/MMOS
. .superpowers/sdd/test-env.ps1
$env:ERP_API_PROXY='http://127.0.0.1:48180'
pnpm --filter @mmos/web-admin dev --host localhost --port 48175 --strictPort
```

从 `http://localhost:48175/` 打开页面并开始飞书登录，全程使用 localhost。端口占用会使上述服务启动失败，核对占用者后选空闲端口并同步修改代理、CSRF origin、回调与飞书安全设置。

本次独立 pack 已验证的 tarball 为 `C:/Users/Administrator/AppData/Local/Temp/mmos-cli-m3-626501c3903c41b18a6dd4643f94edda/mmos-cli-0.1.0.tgz`，版本 `@mmos/cli 0.1.0`。在终端 C 运行以下命令，用本工作区安装产物执行后续流程。

```powershell
function mmos-cli { & 'C:/Users/Administrator/AppData/Local/Temp/mmos-cli-m3-626501c3903c41b18a6dd4643f94edda/install/node_modules/.bin/mmos-cli.cmd' @args }
$env:MMOS_CLI_HOME=Join-Path $env:LOCALAPPDATA 'mmos-cli-m3-manual-20261113'
mmos-cli --help
```

已验证的隔离自动化重放入口如下。它创建 Pytest-owned 测试库，使用真实 Django/Vite 随机端口与合成 Session fixture，结束后停止服务。它可验证自动化闭环，真实本人 SSO 仍按上述步骤验收。

```powershell
Set-Location C:/Users/Administrator/.codex/worktrees/53db/MMOS
. .superpowers/sdd/test-env.ps1
pnpm test:e2e:cli
```

## 用户本人先走一遍

完成上述隔离服务、本人 SSO 与测试需求准备后，用户本人先完成下列最短流程，再安排测试员。当前状态为待验收。

1. 用 `mmos-cli profile add acceptance --url http://localhost:48175` 配置环境，再 `mmos-cli profile use acceptance`。
2. 执行 `mmos-cli auth login --no-wait --scopes requirement:read,requirement:unpublish`，在返回的 verification_uri 用本人 ERP Session 核对授权范围，然后 `mmos-cli auth wait --request-id ID`。授权覆盖本人当前可见对象，领域权限实时裁决。
3. 执行 `mmos-cli requirement get --id ID` 和 `mmos-cli schema requirement.unpublish`，选择当前可撤回发布的测试需求，按 schema 将真实 `id`、`version`、`reason` 写入本地 payload.json。
4. 执行 `mmos-cli operation plan --command-id requirement.unpublish --data @payload.json`。预期返回 plan UUID、confirmation_url 和有效期，退出码 10。
5. 执行 `mmos-cli operation get --id UUID`，在返回的 confirmation_url 登录本人 ERP Session，逐项核对服务端对象、版本、原因、关联事实、影响及到期时间，勾选后确认。页面应标记 CONFIRMED，需求仍未撤回发布。
6. 在五分钟原有效期内执行 `mmos-cli operation execute --id UUID --idempotency-key acceptance-20261113-unique`。成功后查询该需求，再用同一 command/key 执行 `mmos-cli operation result --command-id requirement.unpublish --idempotency-key acceptance-20261113-unique` 核对回执。

Session 确认不证明真人在场。确认只记录计划状态，执行是独立动作。禁止用 `--yes` 跳过。失效、权限变化或 PLAN_STALE 时重新读取业务对象并重新计划。收到 EXECUTION_OUTCOME_UNKNOWN/exit6 时保留原 command、plan、key，直接查询 operation result。NOT_OBSERVED 仍不能证明未执行，显式重发需使用原请求和原 key。查询回执支持计划到期、消费后以及重新授权后的当前 grant。金额采用十进制字符串，累计回款使用 cumulative_amount，实际收入使用 cash_entry_id。

## 测试员人工清单

以下项目均待用户安排的测试员验收，自动化证据见下表及实施报告。

- [ ] 用户本人先行流程已完成并记录环境版本、账号角色、command、plan UUID、key、request_id 和实际结果。
- [ ] 默认授权仅有读取范围，敏感命令需要独立 scope，撤销 grant 或员工权限后拒绝操作。
- [ ] Session 确认页显示服务端决定、版本、金额字符串、证据、成员、关项目/建组/财务交接影响和到期时间。确认前后业务均保持原状态，CLI execute 后才产生业务效果。
- [ ] Bearer、不同员工、缺 CSRF、过期、变更版本及失权均拒绝确认或执行。URL 参数无法替换影响，HTML 文本按文本显示。
- [ ] 六种固定审批逐一核对实际待办类型、approve/return、独立 scope，子项目和其他待办类型拒绝。
- [ ] 旧交付仅 flow_revision<7，rev7 经营确认仅本人 PM。阶段/最终交付保留停用说明。
- [ ] 财务按开票、组开票、冲销、累计登记、实际收入、追加分配、整组零额分别验证。核对整组项目范围、零额成员、文件用途及版本，JSON number 金额拒绝。
- [ ] 在验收环境模拟执行响应丢失后按原 command/key 查回执，确认只有一笔业务与执行回执。相同 key/不同参数冲突，成功回执不会再执行或重新准备文件。
- [ ] 旧 receipt create/allocate 显示替代入口，receipt.reverse/allocation.reverse 显示业务未提供，执行入口拒绝。
- [ ] 桌面与手机可完整阅读并确认，退出失败保留实际错误，401 清理前端身份。

## M3 逐命令状态（2026-11-13 历史快照）

以下表格及数量记录当时的 M3 验收，不是当前的可执行清单。表中的四个旧直接开票／零额办结入口现已停用：正金额通过 PMO 开票申请、财务确认公司及 `billing-application.invoice.create` 登记；全零申请通过 `finance.billing-application.complete-zero` 办结。操作前以当前包的 `mmos-cli schema --replacements` 和目标命令的 schema 为准。

数据核对源为 `contracts/cli/manifest.json`。每行 scope 为独立授权项，仍需员工真实领域权限及当前对象可见性。available 表示已登记接入。所有 session 命令默认 TTL 五分钟，执行前重新授权、检查版本和领域关联事实。下表证据路径相对于 `apps/erp-server/tests/`，参数化节点的具体 command/action/decision 在括号标明。

| command | availability / revision | 版本与对象限制 / 停用原因 | 独立 scope | 精确测试证据 |
| --- | --- | --- | --- | --- |
| `requirement.unpublish` | available / 1 | 可撤回发布需求，版本/期限/活动申请及关联项目校验 | `requirement:unpublish` | test_cli_plans.py；test_requirement_unpublish.py::test_manual_unpublish_records_reason_and_keeps_record |
| `application.direct-initiate` | available / 1 | 普通申请，本人及当前直接立项政策，禁止子项目 | `application:direct-initiate` | test_cli_sensitive_domains.py::test_direct_initiation_pure_preview；test_cli_sensitive_approvals.py::test_direct_initiate_action_requires_real_ordinary_type |
| `project.reassign` | available / 1 | 当前可改派项目，有效目标 PM 与角色快照 | `project:reassign` | test_cli_sensitive_domains.py::test_reassign_binds_target_employment_and_rejects_disabled |
| `project.void` | available / 1 | 原领域允许作废的项目及阻断关联 | `project:void` | test_cli_sensitive_domains.py::test_project_void_preview_and_execute |
| `trial.result` | available / 1 | trial_id、版本与 SUCCESS/FAILURE 证据；legacy/rev7 沿原生命周期 | `trial:result` | test_cli_sensitive_domains.py::test_trial_preview_and_execute（result=SUCCESS/FAILURE） |
| `acceptance.confirm` | available / 1 | 仅 workflow_version=1；accepted 由命令固定，批次版本及原领域状态校验 | `acceptance:confirm` | test_cli_sensitive_domains.py::test_acceptance_preview_and_execute[acceptance.confirm] |
| `acceptance.customer-return` | available / 1 | 仅 workflow_version=1；accepted 由命令固定，批次版本及原领域状态校验 | `acceptance:customer-return` | test_cli_sensitive_domains.py::test_acceptance_preview_and_execute[acceptance.customer-return] |
| `acceptance.void` | available / 1 | 仅 workflow_version=1；accepted 由命令固定，批次版本及原领域状态校验 | `acceptance:void` | test_cli_sensitive_domains.py::test_acceptance_preview_and_execute[acceptance.void] |
| `settlement.billing-request.complete-zero` | available / 1 | 单项、无组、零额，已有有效开票分配拒绝 | `settlement:billing-request:complete-zero` | test_cli_sensitive_domains.py::test_zero_request_binds_unversioned_target；test_cli_finance_preview.py::test_zero_group_internal_fix_keeps_public_single_guard |
| `project.delivery.establish` | available / 1 | 仅 flow_revision<7，原领域状态/权限/阻断项 | `project:delivery:establish` | test_cli_delivery_matrix.py::test_delivery_preview_and_execution（action=establish） |
| `project.delivery.start` | available / 1 | 仅 flow_revision<7，原领域状态/权限/阻断项 | `project:delivery:start` | test_cli_delivery_matrix.py::test_delivery_preview_and_execution（action=start） |
| `project.delivery.final-review` | available / 1 | 仅 flow_revision<7，原领域状态/权限/阻断项 | `project:delivery:final-review` | test_cli_delivery_matrix.py::test_final_delivery_checks_valid_batch_totals（action=final-review） |
| `project.delivery.reopen` | available / 1 | 仅 flow_revision<7，原领域状态/权限/阻断项 | `project:delivery:reopen` | test_cli_delivery_matrix.py::test_delivery_preview_and_execution（action=reopen） |
| `project.delivery.settle` | available / 1 | 仅 flow_revision<7，原领域状态/权限/阻断项 | `project:delivery:settle` | test_cli_delivery_matrix.py::test_final_delivery_checks_valid_batch_totals（action=settle） |
| `project.delivery.close` | available / 1 | 仅 flow_revision<7，原领域状态/权限/阻断项 | `project:delivery:close` | test_cli_delivery_matrix.py::test_final_delivery_checks_valid_batch_totals（action=close） |
| `project.delivery.update-plan` | available / 1 | 仅 flow_revision<7，原领域状态/权限/阻断项 | `project:delivery:update-plan` | test_cli_delivery_matrix.py::test_delivery_preview_and_execution（action=update-plan） |
| `project.delivery.pause` | available / 1 | legacy/rev7 分别按原权限；rev7 本人 PM 与维护规则 | `project:delivery:pause` | test_cli_delivery_matrix.py::test_delivery_preview_and_execution（action=pause）；test_revision7_maintenance_uses_mapped_key[pause] |
| `project.delivery.resume` | available / 1 | legacy/rev7 分别按原权限；rev7 本人 PM 与维护规则 | `project:delivery:resume` | test_cli_delivery_matrix.py::test_delivery_preview_and_execution（action=resume）；test_revision7_maintenance_uses_mapped_key[resume] |
| `project.delivery.confirm-operating` | available / 1 | 仅 rev7，本人 PM | `project:delivery:confirm-operating` | test_cli_delivery_matrix.py::test_revision7_maintenance_uses_mapped_key[confirm-operating] |
| `project.delivery.stage-deliver` | not_enabled / 1 | DELIVERY_APPROVAL_REQUIRED，阶段和最终交付请使用ERP审批流程 | `project:delivery:stage-deliver` | test_cli_sensitive_domains.py::test_delivery_disabled_operations |
| `project.delivery.final-deliver` | not_enabled / 1 | DELIVERY_APPROVAL_REQUIRED，阶段和最终交付请使用ERP审批流程 | `project:delivery:final-deliver` | test_cli_sensitive_domains.py::test_delivery_disabled_operations |
| `settlement.receipt.create` | not_enabled / 1 | LEGACY_RECEIPT_REPLACED，旧回款登记已停用，请使用 settlement.income.create 或 settlement.invoice.register-receipt，资金流水使用 cash_entry_id | `settlement:receipt:create` | test_cli_sensitive_finance.py::test_legacy_commands_are_explicitly_disabled_before_business（command=settlement.receipt.create） |
| `settlement.receipt.allocate` | not_enabled / 1 | LEGACY_RECEIPT_REPLACED，旧回款分配已停用，请使用 settlement.income.allocate 并提供 cash_entry_id | `settlement:receipt:allocate` | test_cli_sensitive_finance.py::test_legacy_commands_are_explicitly_disabled_before_business（command=settlement.receipt.allocate） |
| `settlement.receipt.reverse` | not_enabled / 1 | BUSINESS_OPERATION_UNAVAILABLE，当前尚无回款冲销业务能力 | `settlement:receipt:reverse` | test_cli_sensitive_finance.py::test_legacy_commands_are_explicitly_disabled_before_business（command=settlement.receipt.reverse） |
| `settlement.allocation.reverse` | not_enabled / 1 | BUSINESS_OPERATION_UNAVAILABLE，当前尚无分配冲销业务能力 | `settlement:allocation:reverse` | test_cli_sensitive_finance.py::test_legacy_commands_are_explicitly_disabled_before_business（command=settlement.allocation.reverse） |
| `settlement.invoice.create` | available / 1 | flow_revision<7，已通过未开票批次、金额目标一致、INVOICE 文件 | `settlement:invoice:create` | test_cli_finance_preview.py::test_legacy_invoice_preview_prepared_execute |
| `settlement.group-invoice.create` | available / 1 | 当前验收组全部正目标及零额成员，购买方一致、READY、全项目授权 | `settlement:group-invoice:create` | test_cli_finance_preview.py::test_group_invoice_prepared_and_reverse；test_rev7_group_invoices.py::test_mixed_zero_member_is_linked_without_fake_receivable |
| `settlement.invoice.reverse` | available / 1 | 含组发票，全关联项目授权，无有效回款分配 | `settlement:invoice:reverse` | test_cli_finance_preview.py::test_group_invoice_prepared_and_reverse；test_cli_finance_concurrency.py |
| `settlement.invoice.register-receipt` | available / 1 | invoice_id/version，cumulative_amount 累计值，禁止减少或转移，仅差额建资金 | `settlement:invoice:register-receipt` | test_cli_finance_preview.py::test_cumulative_preview_and_execute |
| `settlement.income.create` | available / 1 | 实际收入>0、至少一条应收关联，固定 expense=0/is_opening=false | `settlement:income:create` | test_cli_finance_preview.py::test_income_execute_safe_projection_and_append；test_cli_sensitive_finance.py::test_income_requires_decimal_strings_with_currency_precision |
| `settlement.income.allocate` | available / 1 | cash_entry_id/version，ACTIVE、非 LEGACY/期初/支出，仅追加应收分配 | `settlement:income:allocate` | test_cli_finance_preview.py::test_income_execute_safe_projection_and_append；test_cli_finance_preview.py::test_income_allocate_rejects_actual_entry_kind |
| `settlement.group.complete-zero` | available / 1 | 全组目标=0、READY、全项目财务读取与开票权限 | `settlement:group:complete-zero` | test_cli_finance_preview.py::test_zero_group_preview_and_execute；test_acceptance_groups.py::test_zero_group_completes_all_members_without_invoice_or_project_reopening |
| `approval.application.approve` | available / 1 | PROJECT_INITIATION + ORDINARY，真实待办类型/轮次/PENDING/版本；decision 由命令固定 | `approval:application:approve` | test_cli_sensitive_approvals.py::test_application_preview_execute[approve]；test_command_scope_is_independent[approval.application.approve] |
| `approval.application.return` | available / 1 | PROJECT_INITIATION + ORDINARY，真实待办类型/轮次/PENDING/版本；decision 由命令固定 | `approval:application:return` | test_cli_sensitive_approvals.py::test_application_preview_execute[return]；test_command_scope_is_independent[approval.application.return] |
| `approval.quotation.approve` | available / 1 | PROJECT_QUOTATION + ORDINARY，真实待办类型/轮次/PENDING/版本；decision 由命令固定 | `approval:quotation:approve` | test_cli_sensitive_approvals.py::test_business_decisions[approve-quotation]；test_command_scope_is_independent[approval.quotation.approve] |
| `approval.quotation.return` | available / 1 | PROJECT_QUOTATION + ORDINARY，真实待办类型/轮次/PENDING/版本；decision 由命令固定 | `approval:quotation:return` | test_cli_sensitive_approvals.py::test_business_decisions[return-quotation]；test_command_scope_is_independent[approval.quotation.return] |
| `approval.acceptance.approve` | available / 1 | PROJECT_ACCEPTANCE 普通项目，真实待办类型/轮次/PENDING/版本；decision 由命令固定 | `approval:acceptance:approve` | test_cli_sensitive_approvals.py::test_business_decisions[approve-acceptance]；test_command_scope_is_independent[approval.acceptance.approve] |
| `approval.acceptance.return` | available / 1 | PROJECT_ACCEPTANCE 普通项目，真实待办类型/轮次/PENDING/版本；decision 由命令固定 | `approval:acceptance:return` | test_cli_sensitive_approvals.py::test_business_decisions[return-acceptance]；test_command_scope_is_independent[approval.acceptance.return] |

38 个 M3 session 登记中 32 个 available、6 个 not_enabled。停用操作保留 schema/help 原因与独立 scope，并在 invoke/plan 前拒绝。scope 不会启用缺失的业务能力。

## 编排与原命令树

| 入口 | 状态与限制 | scope / 证据 |
| --- | --- | --- |
| operation plan | 本地 manifest revision，服务端纯预览，返回确认 URL，exit10 | 目标 command 的独立 scope；packages/mmos-cli/tests/m3.test.ts、process.test.ts |
| operation get | 当前 actor+原 grant 读取，业务不执行 | 目标 command scope；test_cli_plans.py |
| Session confirmation | 同员工 Session+CSRF，空 POST，只记 CONFIRMED | 目标原 grant 当前有效且 scope 符合；CliPlanPage.test.tsx、test_cli_browser.py |
| operation execute | 原 plan UUID+key，不接受替换 data/command，服务端原子执行 | 目标 command scope；test_cli_plans.py、test_cli_plan_concurrency.py、packages/mmos-cli/tests/process.test.ts |
| operation result | command+原 key，当前授权读取，支持换 grant 和过期/消费后恢复 | 目标 command scope 及当前结果读取权限；test_cli_plans.py、packages/mmos-cli/tests/m3.test.ts |
| approval review | 先 approval.get 查真实类型，固定映射上述六命令，然后给 plan 指引 | approval:read 及具体决定 scope；packages/mmos-cli/tests/process.test.ts |
| call 与友好敏感命令 | 与上述相同确认/停用门禁，禁止 --yes | packages/mmos-cli/tests/process.test.ts |

M0/M1 的 auth/profile/whoami/doctor/capabilities/schema/skills/shortcuts、只读命令及 M2 普通 create/update/submit/withdraw、requirement.claim、project.update、file.upload/download 沿用既有入口。其逐命令 scope/revision/input/output 以随包 schema 和完整 manifest 为准，覆盖 test_cli_commands.py、test_cli_auth.py、test_cli_m1b.py、test_cli_annotation_reads.py、test_cli_event_projection.py、test_cli_writes.py、test_cli_m2_domains.py、test_cli_files.py。file.upload 使用独立 multipart/upload_receipt 协议。

## 验证范围与已知结果

本地 CLI 164 项、UI 影响组 107 项、真实隔离浏览器 2 项通过。独立打包版本 0.1.0 已在 workspace 外 npm 安装，并断言 help 的 operation、schema 的 Session 与三类停用原因及独立 scope、随包 Skills 的原 command/key 恢复说明。安装包路径及逐批后端文件/日志由实施验收报告保存。

历史精确基线保留以下差异。requirement relist 的 LEGACY/GRANULAR 返回 can_relist=true，旧交付测试仍向停用 receipt 入口请求 200，错误项目利润文件得到 422 而测试期望 404，验收组非最终项目状态为 STAGE_DELIVERED 而测试期望 OPERATING，other_member income targets 得到 403 而测试期望 200。rev7 试标失败的旧测试缺产出来源，granular catalog 的旧集合也在900a147c精确节点失败。Web App 的三项无关标题/权限文案失败已在 db9011d7 独立 archive 重现。验收组零额及 mixed-zero 历史失败经 Task4 必要修复后通过。

当前仅有局部和受影响域验证，完整后端与全 Web 未重跑，远端 CI 未运行。Task5 双轴 gate、最终分支审阅及人工验收尚待协调完成。


### 2026-11-13 财务计划 GET 修复验证

七个财务命令的计划读取改走领域公开只读授权，覆盖保存和实时关联对象；创建动作不再依赖尚不存在的结果引用。GET 保留安全事实摘要与金额字符串，允许当前仍有读取权限的原 actor/grant 查看过期、已消费计划；首次确认和执行仍重新校验写入条件，成功回执恢复独立。

本轮真实 PostgreSQL 定向验证五文件116项通过；最后财务预览文件34项通过，二者有重叠，不相加。覆盖七类 GET/Session GET 相同投影、到期、消费、原键重放、lookup、撤权及隐藏关联。10项财务竞争测试通过 `pg_blocking_pids` 确认真实锁等待后再放行。

`pnpm test:e2e:cli` 最终 Chromium **3项通过（57.4秒）**：保留原M2核心链与M3敏感动作确认/失响应恢复链，新增真实CLI资金 plan → get → 浏览器Session确认 → execute → result，并验证消费后get与同键重放。使用独立财务profile和最小财务读写授权的合成员工，未改变生产权限规则。Ruff/ESLint、工作区TypeScript、Django check、Migration漂移检查及契约一致性检查通过。CLI源码、DTO、路由与模型未变；无新增pack要求。

以上仍为本地受影响范围证据，未运行完整远端CI或真实SSO/TOS验收；最终独立复核与人工验收由协调者继续完成。
