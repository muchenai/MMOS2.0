# 子项目可编辑预填验收（2026-10-20）

## 交付范围

在隔离工作区 `codex/subproject-editable-fields` 完成，基线为 `95855280ea5219e2a3f711d6e7a2172e0154ee16`。本节记录初次验收时的状态：未提交、推送、合并或部署；未修改业务库与运行服务。无需新增数据库 Migration，沿用申请已有快照及 details。

- 子项目复用普通立项的业务资料与人员分工组件。选择主项目后预填客户、客户经理、任务类型、起始日期、终端、密级、项目标记、PA、QA 负责人、代理 PM、带教 PM，允许独立编辑，可选项可清空。
- 客户默认与主项目相同，可以修改；生成编号使用最终客户前缀。不反写主项目，也不调整其票款事实。
- PM 仍固定本人；有当前 PMO 资格及相应权限时可指定合格 PM，保留原有直接立项和 PM 审核规则。
- 最终子项目资料与原始继承证据分离。保存、重开及刷新父版本不会覆盖已保存的子项目编辑。更换主项目需确认并重新预填，保留子项目名称和独立报价。
- 主项目报价预填不扩大既有项目/报价读取范围。客户变更必须重新确认报价，显式 null、字段省略、A→B→A 及保存重开均不能绕过确认。
- 历史草稿不新增原先没有的必填要求；未绑定 ID 的历史角色文本在未编辑时保留，显式清空才删除。子项目项目标记兼容既有 1000 字符上限，普通立项仍为 200。
- 新增候选接口受子项目发起资格约束，只返回必要候选信息；OpenAPI 快照及生成客户端已更新。

## 验证证据

所有数据库测试仅使用 PostgreSQL 18 的隔离测试库，无真实飞书外部调用。

| 验证 | 结果 |
| --- | --- |
| 前端完整 ESLint、TypeScript、Vitest、生产构建 | 通过；87 文件、951 测试 |
| 后端子项目、PMO、项目 V1 相关回归 | 332 通过 |
| 最终报价确认边界专项 | 32 通过；与上一行有重叠，不作唯一用例数相加 |
| 真实浏览器 PM/PMO、子项目独立客户与角色、保存重开、审批及撤权 | LEGACY 7、GRANULAR 7，均通过 |
| Ruff / 格式检查 | 通过；805 文件格式一致 |
| Django check / migrate --check / Migration 漂移 | 通过；无新增漂移 |
| OpenAPI / 生成客户端一致性 | 通过 |
| git diff --check | 通过 |
| 限定代码复审 | 最终无遗留发现 |

后端广回归完成后，最后收紧了“省略报价确认字段”的兼容回退；新增四条回归先失败后修复，专项 32 条通过。未将广回归误记为最后四条改动之后再次全量执行。

完整前端构建仍提示部分压缩后分块大于 500 kB，不影响构建通过；本轮未扩展为打包重构。

## 实际截图与本地日志

以下为真实运行截图，使用合成人员与客户。检查了桌面、390 像素窄屏及普通立项共享组件，没有横向溢出；未交付加载中的截图。

- [子项目桌面截图](../../../tests/e2e/test-results/project-GRANULAR/subproject-initiation-edit-2af9d-es-final-roles-and-customer-chromium-project/editable-child-desktop.png)
- [子项目窄屏截图](../../../tests/e2e/test-results/project-GRANULAR/subproject-initiation-edit-2af9d-es-final-roles-and-customer-chromium-project/editable-child-mobile.png)
- [普通立项适配截图](../../../tests/e2e/test-results/project-GRANULAR/pmo-initiation-PMO-establi-49a34-ut-review-from-shared-claim-chromium-project/pmo-ordinary-draft.png)

工作区本地日志：`scratch-frontend-final.log`、`scratch-e2e-final.log`、`apps/erp-server/scratch-backend-final.log`、`apps/erp-server/scratch-quote-final.log`。截图和日志为本地忽略产物，不作为已提交文件承诺。

## 清理与后续边界

真实浏览器测试创建的两套数据库由测试运行器删除并验证不存在。最后清理并验证不存在的本轮 Pytest 数据库为：

- `test_mmos_granular_39a6b6007ae94262cf7a`
- `test_mmos_granular_4e1e905272fe655506c7`

仅删除核实无连接且归属本轮的测试数据库，未停止共享测试容器，主工作区既有改动保持不变。提交、合并、推送及服务切换需后续明确指令。

可复用经验：跨字段确认状态必须由服务端持久化，区分“缺省”和“显式 null”；历史角色显示文本不能被未编辑的空 ID 擦除；Windows 上避免共享组件 `.tsx` 与工具 `.ts` 仅大小写不同的同名模块，防止解析阴影。

## 提交前环境复验

用户随后明确授权提交、合并到 main 并推送，不包含服务切换或业务库修改。

第一次后端全量运行在隔离工作区内的深路径 `.venv` 中，飞书 SDK 的一个模块绝对路径达到 264 字符：PowerShell 能列出文件，但 Python 普通路径 `exists/stat` 失败，SDK 导入报 `ModuleNotFoundError`，导致三项长连接测试失败。已停止该轮测试，而非将不完整结果记为通过。

仅将本轮 Python 环境设为 `D:/work/mmos-venvs/subproject-editable-fields`，执行 `uv sync --frozen`；未改依赖版本、业务代码或系统长路径策略。SDK 导入成功，三项失败用例重新运行全部通过（11.46 秒，保留两条上游弃用警告）。后续全量复验按测试文件均衡分成四组，数据库与 Redis 库同时隔离，避免共享缓存污染。

最终全量收集 3,895 项，四组均退出 0：974 通过；974 通过；971 通过、3 跳过；972 通过、1 跳过。合计 **3,891 通过、4 跳过**，最长一组 17 分 49 秒。跳过项为需显式启用的人事浏览器、人事执行浏览器及同步中心浏览器专用入口，不计作通过。保留两条飞书 SDK 上游弃用警告。

提交前再次完成前端全量 **87 文件、951 项通过**，ESLint、TypeScript、生产构建、Ruff、格式检查、Django check、迁移完整性、模型漂移、契约一致性及暂存区差异检查均通过。此次全量结果替代初次验收的相关后端子集结果，不将历史子集与全量数相加。

远端 main 再次核实仍为基线 `9585528`，因此本轮采用快进合并，不引入未验证的其他代码。保留隔离工作区用于查看实际截图与测试日志；原主目录的出勤页面、部署配置、CLI 设计等未提交内容不在本次提交范围内。
