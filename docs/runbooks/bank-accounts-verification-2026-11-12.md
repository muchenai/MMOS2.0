# 银行管理开发验证（2026-11-12）

## 交付状态

实现位于固定 `codex/develop` 工作区。此次仅执行开发与隔离验证，未提交、合并、推送、迁移运行数据库、更新 4185 或导入真实银行流水。开发起点为 `9345e4803e3269a7e93cdfab7f755e83ca0d02c1`，期间保留其他会话集成的招聘提交和正在进行的考勤改动。

已完成银行机构与账户、期初确认及显式账户模式启用、历史归属、逐账户资金概览、四种银行流水适配、预览与逐行入账/匹配/跳过、重复检测与幂等、原件追溯、业务后关联、核对、内部转账配对及单边在途。页面使用 Ant Design。

新增迁移为 annotation `0129_banking`、`0130_bank_imports`、`0131_bank_transfer_intents` 和 iam `0042_bank_permissions`。运行环境更新时需完整应用迁移图并核对财务角色权限。

## 验证证据

- 四份原文件只读解析：工行 9、农商行 3、中行 22、招行 21 条均可解析。招行样例删减的完整性警示保留；真实账号、金额和原文件没有写入测试夹具或仓库。
- 银行与原现金业务联合回归：151 项通过（`scratch/bank-final-backend-combined.xml`）。
- 最后修订后银行全套及真实 HTTP 接口测试：56 项通过（`scratch/bank-final-complete.xml`），包括历史停用账户选择、500×500 候选分页规模、单边在途、导入后关联及匹配已有账不重复增加资金。
- 前端银行及受影响现金、导航、权限、发票收款组件测试：140 项通过（`scratch/bank-frontend-final-verification.json`）；随后权限属性变更回归单独通过（`scratch/bank-transfer-revoke-green.json`）。
- Chromium 页面测试：4 项通过（`scratch/bank-browser-final-v3.log`），覆盖明确初始化/启用、1280px 与 390px 导入预览及确认、在途→配对→撤销。浏览器使用真实组件和合成接口；真实后端资金效果由上述 HTTP/数据库测试验证。
- Python 共享静态入口通过；Django check 无问题，makemigrations 检查无漂移。前端 ESLint、TypeScript 与生产构建通过；构建保留现有大文件提示。
- 已重新导出 Ninja OpenAPI 并生成 API Client。独立审查提出的问题均已修复，最终定向复核无 P1/P2 阻断问题。
- 测试使用专属 PostgreSQL/Redis；结束时已清理所属容器和私有测试环境文件。

以上为本地相关范围验证，不代表全仓测试或指定提交的远端 CI 已通过。正式完整银行导出文件的整期余额核对，需要在后续授权初始化与导入时执行。

操作说明见 [银行账户与流水导入](bank-accounts-and-statements.md)。
