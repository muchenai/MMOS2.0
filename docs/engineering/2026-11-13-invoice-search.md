# 开票台账搜索调整

用户要求：搜索框参考立项申请页面，删除开票台账刷新按钮；历史开票项目选择器改为收款台账的名称/编号输入后搜索。

## 实现

- 开票事项使用现有 commercial 筛选栏，桌面搜索框340px，窄屏260px，与立项申请相同的Ant Design搜索图标、边框及清除交互。保持事项原有客户/项目/验收编号搜索范围，不增加无接口依据的PM搜索。
- 开票事项和历史开票移除刷新按钮，错误重试保留。
- 历史开票复用收款台账的提交式项目关键词控件：输入不查询，按钮/回车提交，清空后搜索恢复列表，提交重置分页，表格分页保留。
- API新增project_search。与原search交集，授权查询后筛选、去重、计数、分页，包含单项目、历史合并组和开票申请成员项目。项目详情专属接口仍锁定当前项目。
- 仅改变查询与界面，不修改模型、迁移和业务数据；OpenAPI与生成客户端同步。

## 验证

前端7文件51项通过，静态、TypeScript和契约检查通过。内置浏览器使用合成数据验证新筛选栏、移除刷新按钮、历史开票编号按钮搜索和名称回车搜索。后端隔离数据库验证单项目、历史合并组、申请合并发票及收款回归；权限审查要求跨成员关键词搜索不使用单一project_id放宽字段范围。

工作区：C:/Users/Administrator/.codex/worktrees/journal-bank-transfers/Intelligent Business Analysis Platform；起点ef25b23785c966971135e1372985ada748a74a9c。用户随后授权本地提交并合入 codex/develop 与 main；提交关系以 Git 记录为准，未授权远端推送或部署。此处为本地专项验证，不代表完整远端CI。

最终后端16项通过（开票项目搜索7项、收款项目搜索9项），Django check及迁移漂移通过，隔离PostgreSQL18/Redis测试服务已清理。真实granular测试先复现self字段权限借本项目ID绕过跨成员搜索的失败，再通过取消锚点字段授权修复；self拒绝、all授权后放行。独立审查复核通过。最终静态检查再次通过，日志D:/work/invoice-search-final.log。

## 提交与集成

功能提交 f112068878a766bfd0dc65caf5a6a9f20ba2b90a。集成前在隔离工作区合入 main 的 7643cf949cb78935c89ac950ba313d7613292f8a，保留银行权限读取优化，无冲突。集成结果静态检查与类型检查通过；前端内容与51项通过版本相同。

集成后端专项 test_invoice_project_search.py、test_bank_accounts.py 共21项通过，Django check与迁移漂移通过，测试容器已清理；日志D:/work/invoice-search-merge.log。
