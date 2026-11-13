# 六项缺陷修复记录

日期：2026-11-12。基于 24563aa5565a139ddac093581f5875bc8f5101a3，在 project-recruitment-tab 工作树实施；尚未提交、合并或部署。

## 范围与规则

- PERM-001：财务转换目录补齐公司余额及日记账新增字段，版本升级为 finance-source-paths.v2。余额查看、开账、更正、核对仍要求独立业务授权，未取消目录覆盖或来源证明检查，未应用业务库权限转换。已转换回执仍沿用原有幂等处理，不强行重新授予权限。
- CO-001：按用户本次最新要求，每次子项目草稿实际保存都校验关联客户 ACTIVE，事务内锁定客户；失败不改变名称、版本、快照。允许按已有流程改选启用客户后保存；已提交申请的审批规则不变。客户停用与公司主体停用不混同。
- UPD-001：可选招聘入口的 options 403 不再广播全局权限变更，入口隐藏；其他招聘请求保留原有拒绝处理，401 仍由客户端撤销登录。
- BAL-001：列表、详情和前端数据过滤层统一将 recorded_actor_name 映射到 recorded_actor 权限；缺权限时过滤姓名。
- DIAG-001：搜索词变化与已选单据分开管理，选择后清空搜索词不清除项目；更换人员、方向或操作仍通过 keyed remount 清除旧对象。
- UI-001：关闭日记账明细先设置 open=false，关闭完成后卸载并恢复触发元素焦点；触发元素不存在则回退至列表容器。

## 验证证据

- 修复前新增后端用例复现财务转换目录阻断及停用客户已有草稿仍可保存；四个浏览器用例在修复前均失败，修复后均通过。
- 后端扩展首轮：195 passed、1 skipped、1 failed。失败为旧转换测试要求客户创建接受状态、开票字段，与当前公司主体规则冲突；已更新为当前字段边界，并补齐项目编号前缀。另使授权版本测试自行建立 AuthorizationRevision，避免依赖上次数据库迁移或其他测试。
- 财务转换及来源证明最终复跑：38 passed。
- 客户停用拒绝保存与切换启用客户：LEGACY/GRANULAR 共4 passed。原子性断言比较完整数据库行，失败不改变版本与快照。
- 前端相关首轮63 passed；新增操作人姓名权限负向测试后 fieldAccess 7 passed。
- 浏览器覆盖真实 Ant Design 交互：操作人显示、搜索选择、Esc 焦点恢复、招聘403下试标确认保留。使用模拟API，不写业务数据、不发送飞书请求。
- TypeScript、生产构建通过；Django check正常、Migration无漂移。生产构建仍有既有大chunk提示。
- 独立代码审查未发现七个生产文件中的确定正确性/权限提升回归；未声称所有历史权限组合均经人工穷举。
- 静态与浏览器最终日志分别保存在 scratch/sixbugs-static-final.log 和 scratch/sixbugs-browser-final.log。未运行远端CI或全仓后端测试。

## 本次文件

后端：finance_conversion_catalog.py、subproject_applications.py 及对应两份测试。
前端：CashRecords.tsx、OperationDiagnosis.tsx、RecruitmentEntry.tsx、recruitment/api.ts、fieldAccess.ts 及 fieldAccess.test.ts。
浏览器：BugAuditHarness.tsx、bug-audit.html、playwright.bug-audit.config.ts、bug-audit.spec.ts。

工作区另有其他会话的界面优化改动，本次未修改或接管这些文件。后续提交必须按上述范围选择文件，不能 git add 全部。

## 2026-11-13 提交合并

用户授权提交合并。功能提交 `51d224b8de557f614ff648fea01d97f86a3e8afc`，开发起点 `24563aa5565a139ddac093581f5875bc8f5101a3`。原工作区其他会话界面优化文件未纳入提交。

集成基线 main/codex/develop 为 `80b8da14295f4c18511bd1a2acd711724a20dbde`，包含银行账户、流水导入和考勤修复。保留银行日记账字段及前后端既有导入ID别名，解决 CashRecords/fieldAccess 冲突。银行新字段明确列为需独立授权的有限集合，不从旧日记账权限自动扩展；目录仍检查遗漏、误授权及未知权限码。新增转换负向测试保证旧日记账查看不授予银行余额查看或账户编辑。

集成后68项前端回归、静态、TypeScript、构建、契约检查通过，Django check和迁移漂移检查正常。构建保留大chunk提示。当前浏览器约定改为内置浏览器，本次未重新做页面验收，历史Playwright证据仅作为原修复自动化记录。

未对业务库执行权限转换，不推送远端、不额外重启服务。本次相对最新main无新增迁移。main热加载运行目录更新随合并生效。

集成后独立PostgreSQL 18数据库：财务转换、来源证明及子项目草稿回归共106项通过。
