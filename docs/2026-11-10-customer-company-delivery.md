# MMOS 2.7.1 客户多公司主体开发交付

> 2026-11-17 更正：签单由 PMO 独立跟进，不阻塞报价或项目启动。本文历史签单前置描述不再适用；当前规则见 `docs/runbooks/project-signing-pmo.md`。启动只要求报价成功、有效管理文档与产出配置。

依据：飞书《MMOS 2.7.1 客户主库多公司主体调整开发交付文档》，文档 BF6Bd1RL0olDBrxXguLcjGb6nWb，读取修订 14。

开发分支：`codex/customer-company-subjects-20261110`，开发基线 `cc524c18`。功能提交为 `8c15158d`。本次开发与本地集成没有操作业务数据库、部署服务或授予实际账号新权限，也未推送远端。

## 已实现的业务范围

| 模块 | 实现 |
| --- | --- |
| 客户与公司主体 | 保留 Customer 作为统一业务客户，新增 CustomerCompany。客户维护业务称呼及签单策略；各主体独立维护简称、全称、原始税号、开票资料与账期。支持查询、新建、版本校验修改、停用和有引用保护的删除。 |
| 主体校验 | 税号全局唯一，比较时统一大小写并去除首尾空白，存储保留原值。主体停用限制新开票，不阻止联系人、立项、拜访和验收维护。 |
| 联系人与立项 | 联系人归属公司主体；立项主体可空，未选择主体不能关联三类联系人。切换客户或主体清空失配角色；POC、客户 PM、资源 BP 保持多选、兼任和可清空。普通立项及子项目入口均适配。 |
| 项目主库 | 展示主体和角色；独立主体更正接口仅接受主体、版本与依据，不能借此修改其他项目字段。更正先核验真实验收/财务处理状态，再原子解除失配角色并记录历史。 |
| 签单与启动 | 待启动项目仅在报价成功、管理表及产出表绑定有效、适用签单已确认时启动。签单最后完成时会触发重新检查；异步派发失败可恢复，重复请求不会重复启动。 |
| 验收开票 | 发起验收必须有主体；合并组要求同客户且同主体，保留各分项。阶段验收和财务推进不擅自改变新流程项目状态，最终验收仍按规则结束项目。 |
| 财务同步 | 主体修改只同步该主体待开票资料；已确认发票保留原快照。账期变化只重算未结清/部分结清记录；无账期保留空日期。版本、归属、重试和错误状态均独立记录。 |
| 历史核对 | 提供只读预检和明确执行的逐项核对命令。原审批组、发票和快照不改写，使用经确认的独立归属记录。冲突、缺少依据及陈旧清单保留待处理；支持失败续跑。 |

## 主要代码位置

- 后端模型及迁移：`apps/erp-server/src/modules/annotation/models/`、`migrations/0116` 至 `0120`。
- 主体接口：`customer_companies_api.py`、`customer_companies_schemas.py`、`use_cases/customer_companies.py`。
- 联系人、项目与立项：`customer_contacts_api.py`、`use_cases/customer_contacts.py`、相关 application/subproject schemas。
- 签单启动：`use_cases/project_startup.py`、`project_signing_management.py`。
- 验收和财务：`acceptance_company.py`、`acceptance_billing.py`、`acceptance_group_handoff.py`、`acceptance_groups.py`、`group_invoices.py`、`settlements.py`、`company_finance_sync.py`。
- 历史核对：`models/company_history.py`、`use_cases/company_history.py`、`management/commands/customer_company_preflight.py`、`customer_company_reconcile.py`。
- 前端：`CustomerCompanies.tsx`、`CompanySelect.tsx`、`ProjectCompanyEditor.tsx`；客户、联系人、拜访、立项、项目、验收及财务页面同步适配。
- API 契约：`contracts/openapi/schema.json`、`packages/api-client/src/generated/schema.d.ts`；未删除既有路径和 schema。
- 权限与审计：IAM permission catalog、权限转换排除清单、annotation 公开服务及 audit 字段白名单。
- 测试：主体/项目关联/财务/历史核对专项 Pytest、相关 Vitest、`tests/e2e/document-specs/customer-contacts.spec.ts`。

## 验证记录

以下均为本地隔离环境验证，不代表远端完整 CI：

- 前端相关 26 个测试文件、243 项通过；复核修正后的 18 项重点测试通过（与前者有重叠，不合计）。
- 浏览器 4 个不同场景通过：桌面 1440px 与窄屏 390px 的联系人/拜访/项目角色流程，以及主体新建/详情。已检查两种尺寸截图。
- 前端 TypeScript、ESLint 和生产构建通过。构建保留现有大体积 chunk 提示，未通过提高阈值掩盖。
- 签单启动 30 项通过，包括派发失败后的恢复和幂等。
- 历史核对与财务组合 45 项通过；历史最后收紧后 17 项通过，包括真实并发写入、续跑、旧组确认归属后实际创建发票。
- 客户、主体、联系人、立项、验收与财务的 244 项集成回归通过（0 失败、0 跳过，约 417 秒）。最后开票校验修复另有 4 项新增回归与 5 项兼容测试通过，未重复跑无关全量套件。
- `pnpm verify:static`、`pnpm contracts:check`、Django system check 和迁移漂移检查通过；隔离 PostgreSQL 中 0116–0120 已完整应用。
- 独立整分支复核发现的开票待办项目/客户错配问题已修复，限定范围复核通过；原失败独立 API 探针重跑通过，未遗留已确认的 P1/P2。

## 后续上线边界

1. 完整执行新增迁移图及 0121 汇合迁移后再更新运行服务，不能让旧 schema 运行新代码。
2. `annotation.change_project_company`、`annotation.reconcile_customer_companies` 均不自动授予现有角色。由管理员按实际职责配置。
3. 历史空主体不会自动猜测。新发起验收前需补齐该项目主体；已存在验收/发票的归属应先按核对作业处理。
4. 历史核对为维护工具，逐项会短暂锁住关联表的写入。使用小批次与维护窗口，不能作为无影响在线批处理。
5. 旧客户财务列保留为历史来源，不再由普通客户维护页面写入。旧 JSON 业务和我方组织公司编号不被误当客户主体迁移。

历史处理步骤、清单格式及失败原因见 [历史核对操作手册](customer-company-history-runbook.md)。


## 本地 main 集成（2026-11-10）

在隔离开发分支集成 main `9c4cbbfd`，保留客户顶级导航、项目名称复制及出勤测试时钟。唯一文本冲突为 annotation 公开服务末尾的独立入口，保留双方服务及导出。新增空操作迁移 `0121_merge_company_subjects_and_attendance_clock` 汇合出勤时钟 0116 与主体历史 0120；不改写任何旧迁移。

重新生成并检查 API 契约：相对功能提交及 main 均未删除既有路径和 schema。合并验证针对共享入口、迁移图、主体/历史核对与出勤时钟，不重复无关业务全量测试。正式运行仍需完整升级 schema，再切换服务与核对历史归属。

合并树验证：75 项后端定向测试、109 项前端定向测试通过；静态检查、TypeScript、Django check 与迁移漂移检查通过。全新隔离 PostgreSQL 中完整迁移图含 0121 已成功应用。以上为本地结果，未运行远端 CI。
