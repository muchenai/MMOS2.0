# 收款台账项目关键词搜索

用户确认将收款台账项目选择器改为“项目名称或编号”输入框与“搜索”按钮，支持回车。只在提交时查询；输入草稿不会触发请求。匹配多个项目时返回所有授权匹配记录，清空后提交恢复全部授权记录。与“搜索台账”业务关键词取交集，提交后回到第一页；重复提交同词也重新查询。

收款记录、应收与逾期均使用此交互。移除项目选择器翻页及刷新按钮，保留台账表格分页。开票和验收选择器不变。项目详情嵌入台账继续锁定项目，禁止关键词扩大项目范围。旧收款筛选 project_id URL 参数退役，新筛选使用 receipt_project_search / receivable_project_search；业务 API 的 project_id 参数保留兼容。

后端两个列表 API 新增 project_search，在原授权查询集上按项目名称或编号部分匹配，再计数和分页；沿用字段搜索权限。无模型和迁移修改，OpenAPI与客户端已重新生成。

本地验证：
- 前端相关 6 文件原 42 项通过；提交状态调整后相关 11 项复跑通过，再补充同词重查与URL恢复用例，新文件 4 项通过（合计覆盖43项）。
- 新增后端搜索9项及银行收款集成3项，共12项通过；Django check、迁移漂移通过。使用隔离PostgreSQL18及Redis，已清理测试容器。
- pnpm verify:static、pnpm typecheck、pnpm contracts:check通过。
- 内置浏览器合成数据验收：输入不刷新，按钮按编号搜索，回车按名称搜索，应收页采用同样操作。未操作真实业务数据。
- 独立只读代码审查无阻断问题。

工作区：C:/Users/Administrator/.codex/worktrees/journal-bank-transfers/Intelligent Business Analysis Platform；起点 b87c29a4834372ba5ec5a8c260575d02dfb56c68。用户随后授权本地提交并合入 codex/develop 与 main；提交关系以 Git 记录为准，未授权远端推送或部署。上述为本地专项证据，不代表完整远端CI。

扩展回归中的8项旧失败已在未修改main b87c29a4上全部复现（44通过、8失败），与改动工作区失败名单一致；失败发生在旧夹具创建缺少银行账户的收付事实时。日志 D:/work/receipt-search-baseline.log。本次不调整这些旧夹具或放宽银行校验。
