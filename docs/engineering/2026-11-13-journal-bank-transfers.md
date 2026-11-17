# 日记账内处理银行转账

## 范围

用户确认：当前开发阶段不考虑旧日记账；银行管理移除内部转账、旧总账、历史归属三个标签。银行管理保留银行汇总、银行账户、导入批次。

日记账收支详情提供关联转账、查看转账、撤销关联；只有一端到账时在详情中指定对方账户并标记待配对，可撤销标记。两笔真实收付继续作为唯一资金事实，不额外创建转账收支。已关联及待配对流水不再提供业务分配入口。现有账户余额和对外收支计算保持不变。

候选接口增加可选 entry_id：先限定当前流水的反向同额候选，再计数分页；仅返回当前流水的关联和待配对记录。日记账详情返回 can_manage_transfer，按既有银行转账权限、字段可见性和流水状态计算。服务端继续校验权限、版本、幂等及关联约束。OpenAPI 与生成客户端已同步。

不改写旧迁移、不清理数据库；旧服务及表不作为前端日常流程暴露。

## 工作区

- 起点：037b2d6858380a05054fe8b9ef9f92052f58a64f。
- 路径：C:/Users/Administrator/.codex/worktrees/journal-bank-transfers/Intelligent Business Analysis Platform。
- 开发使用 detached HEAD；本报告记录开发验收结果。用户随后授权本地提交并合入固定开发分支和 main；具体提交及集成关系以 Git 记录为准，未授权远端推送或部署。

## 本地验证

- Ruff 与格式检查、ESLint：pnpm verify:static 通过。
- TypeScript：pnpm typecheck 通过。
- 构建：pnpm build:web 通过；保留现有大 chunk 提示。
- 契约：pnpm api-client:generate 与 pnpm contracts:check 通过。
- 前端专项：7 个文件 62 项通过，包含银行管理、日记账、权限、转账、原业务操作与概览；既有 Descriptions 布局警告仍存在。
- 后端专项：test_journal_transfers、test_bank_transfers、test_bank_balances、test_bank_cash_integration、test_bank_account_only、test_bank_http，共 26 项通过。使用隔离 PostgreSQL 18 和 Redis 容器，测试后已清理。
- Django check 和 makemigrations --check --dry-run 通过，无数据库迁移。
- 内置浏览器：合成数据验证银行页面仅有三个保留标签；日记账从转出流水关联转入流水，双方显示已配对；填写原因撤销后恢复未关联，两笔收付和账户余额不变。未对真实业务数据进行操作。
- 验证针对本地未提交改动，不代表完整远端 CI。

Windows 后端环境使用短路径 D:/work/venvs/mmos-journal-transfers 避免 SDK 路径过长；提交态测试门禁要求干净 HEAD，开发验收时尚未获提交授权，因此采用独立临时执行器复用门禁的隔离服务及环境配置运行 pytest，未放宽仓库检查规则。

## 本地集成验证（2026-11-13）

功能提交：168d88de03dc761a03ba8c3a0e885749979b0f43。隔离工作区合入 main 的 fff0a1bd9c2cd5a5cd6c04978201c90227e2b488，无冲突，保留已有界面文案精简。合并结果重新通过 pnpm verify:static、pnpm typecheck 和相同 7 文件 62 项前端回归。后端、契约及 API Client 与功能提交保持相同内容，沿用前述 26 项后端专项证据。随后以此验证结果串行快进固定开发分支和 main；未推送。
