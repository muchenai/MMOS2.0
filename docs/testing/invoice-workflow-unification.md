# 验收待办与开票事项统一验收记录

## 范围

本次开发基于 `16e209371310101c46a05b429bcd9252bd641c5b`，仅修改 notification-center-layout 隔离工作区。验收审核统一到现有范围内的 PMO 待办，财务统一查看新旧开票事项和实际发票历史。保留现有项目结束、回款、冲销、零金额及历史部分开票规则。

## 验证矩阵

| 边界 | 必须验证的结果 |
| --- | --- |
| PMO 路由 | 当前可处理的验收详情跳转对应待办；待办范围外的用户不因 PMO 身份获得全局处理权 |
| 财务权限 | 财务仅有发票查看/登记权限时，不能通过验收详情、待办或直接 API 审核验收 |
| 列表分页 | 新申请、旧单笔和旧组汇总后统一排序、搜索、状态筛选，再计算 count 和分页 |
| 预留 | 已进入申请的批次不重复出现为旧任务，申请本身仍可见；跨项目申请仍检查全部成员权限 |
| 反馈 | “反馈开票问题”保留原因与记录，交回 PMO 安排，不修改验收通过事实或项目状态 |
| 财务事实 | 部分开票、零金额确认、整票冲销、已占用回款和目标变更继续遵循原校验 |
| 链接 | 旧 applications/requests/invoices 查询入口与旧详情链接仍可访问对应内容 |
| 字段 | 隐藏或脱敏字段不能通过搜索、状态筛选、统一列表成员或原件入口泄露 |
| 前端 | 财务台账只有“开票事项”和“历史开票”；项目财务与台账使用同一事项来源 |

## 验证结果

前端定向 10 个测试文件共 210 项通过；“需补充资料”文案校准后，统一事项组件另跑 6 项通过。TypeScript 与修改范围 ESLint 通过。合成 Playwright 在 1280px、390px 两个视口通过，共 2 项，覆盖统一列表、分页搜索状态请求、详情跳转、开票反馈、普通/冲销发票和待办审核入口。

较广的前端回归初次为 272 项通过、28 项失败；其中本次改动相关的 5 项已修正。其余 23 项（AcceptanceGroups 5 项、GranularSettlement 18 项）在从起点提交解出的不可变源码副本上逐名复现，对照运行共 55 项、32 通过、23 失败。不将这些结果表述为完整前端套件通过。

后端隔离 PostgreSQL 18 / Redis 验证共 58 项全部通过：新增统一流程 19 项、已有开票申请 15 项、申请发票 13 项、验收入口 11 项。覆盖 V1/V2 财务审核禁止、PMO 范围、反馈后重新安排、预留去重、拆分后的搜索与项目过滤、目标上调/下调、零金额、失败交接、资料过期、字段权限和跨项目只读。规模用例从 2 条增加到 42 条时查询数均为 39；这证明该用例未按历史行数增加查询，不代表生产大数据量延迟压测通过。

`pnpm verify:static`、TypeScript、`pnpm contracts:check`、Django system check、Migration 漂移检查和 Vite 生产构建均通过。没有新增数据库迁移。独立审查发现的七项权限与完整性问题已修复，最终规格与质量审查均通过；前端筛选门禁与 Hook 依赖最终复测 16 项通过。生产构建仍有既有的大分块提示；Pytest 的 `record_property` 与 xunit2 兼容性提示不影响测试结果。

浏览器使用受控合成 API，不代表真实业务账号或生产服务验收。未执行完整远端 CI，也未声称完整前端套件通过。

### 本地证据

- 后端：`scratch/acceptance-unification/invoice-final-tests.xml`（58 项通过，查询数属性保留）。
- 前端定向：`scratch-invoice-targeted.log`（210 项）；最后修复复测：`scratch-invoice-final-frontend.log`（16 项）。
- 基线对照：`scratch-invoice-baseline.log`；较广回归原始记录：`scratch-invoice-regression.log`。
- 合成浏览器：`scratch-invoice-browser.log`；截图：`scratch/invoice-workflow/matters-1280.png`、`matters-390.png`。
- 完整静态检查：`scratch-invoice-static.log`；契约：`scratch-invoice-contracts.log`；生产构建：`scratch-invoice-build.log`。
- 独立审查及逐项复审：`.superpowers/sdd/invoice-workflow-unification/review-report.md`。

## 运行环境边界

不提交、合并、推送或部署；不更新 main 热加载服务，不执行历史业务数据转换。后端测试只使用本任务拥有的隔离 PostgreSQL 18 和 Redis。合成浏览器验收与真实业务账号验收分别记录，不混淆为生产验收或完整远端 CI。
