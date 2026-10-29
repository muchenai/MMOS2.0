# 历史项目正式导入设计
日期：2026-10-23。用户已确认在项目主库显示并正常维护，先做预览页，在页面明确选择经理。

## 范围
- 既有 154 个审计候选仅作为私有输入文件，139 个进入预检、15 个带暂缓原因；不硬编码客户 ID、人员或真实项目到代码/测试。
- 客户本批默认字节，状态固定 OPERATING（进行中），保留原编号。创建前重新核对客户、编号和规范化名称。
- 无 PM、PM 资格失效、重名、编号冲突、公式/错误编号或源数据暂缓原因均阻止所选条目确认；不默认绑定操作者，不按姓名自动绑定。
- 本轮不部署、不修改业务数据库、不提交真实出勤工资、不修改飞书源表、不赋权、不推送。

## 模型与业务边界
Project 新增 project_origin=NATIVE|HISTORICAL_IMPORT（默认 NATIVE，现有数据不改变工作流）。历史导入为普通、非 legacy、有真实 PM 的项目；仅为该来源豁免 requirement，保持普通原生及子项目约束。
Project 新增 historical_import_metadata JSON（来源批次/行键/源表链接与名称，严格字段，不含工资）。禁止普通编辑 DTO 修改来源、原编号或导入证据。
HistoricalProjectImportBatch 保存 actor、idempotency_key、fingerprint、result（行键/项目ID/编号）、created_at，actor+key 唯一。
通过 annotation services 公开入口调用用例；新建项目、导入批次、真实初始状态事件与 audit 事务一致。无需求、无立项申请、无试标和报价。采用现行 commercial_workflow_version=2，不初始化金额。
旧 legacy 隐藏规则不动。不使用隐藏 legacy 假装完成，不把“进行中”当作前序审批完成证据。

## 权限
入口复用当前完整 PMO 直接立项/分配 PM 资格（pmo_initiation_allowed / require_pmo_initiator），并确认全量项目查看和基础维护能力。无新账号授权；普通 PM 即使手工调用也拒绝。
经理复用 selected_pm/current pm_candidates 实时资格，不以来源姓名建立身份。所属 PM 和 PA 的现有项目、出勤数据范围不扩大。

## 接口（/api/v1/annotation-projects）
GET /historical-project-import/capabilities -> {allowed:boolean}
POST /historical-project-import/preview
输入 {customer_id:number, rows:HistoricalProjectImportRow[]}
行 {row_key:string, project_code:string, project_name:string, pm_id:number|null, source_url:string, source_label:string, hold_reason:string, selected:boolean}；最多500条，row_key唯一；字段长度有界，拒绝额外字段。
输出 {rows:[同输入字段+pm_label:string+issues:string[]], ready_count:number, blocked_count:number, selected_count:number, confirmation_token:string|null}。
预览允许 PM 空，显示问题，不写数据库。所有候选参与批内查重；仅当所选集合非空且全部通过时返回绑定 actor、完整规范化所选数据和当前客户/PM事实的签名 token（15分钟）。
POST /historical-project-import/confirm 输入 {confirmation_token:string, idempotency_key:string}。
输出 {created_count:number, items:[{row_key,project_id,project_code}], replayed:boolean}。
确认独立鉴权、校验 token/actor/期限、重新锁定客户和 PM、重新查重。并发唯一冲突转409且整单回滚。同 actor/key/内容重放原结果；不同内容复用key返回409，重放不能泄露已失权项目。

## 前端
项目主库添加权限受控“历史项目导入”入口，路由 /projects/historical-import。复用 Ant Design、Pearl Blue、PmoPmSelect、生成API client。
本地导入固定 JSON 候选文件（浏览器解析，限制文件大小/500条/字段），提供样例下载与说明，不读取工资文件或自动抓取飞书。
客户选用现有搜索组件，以名称字节定位候选但必须明确唯一客户 ID；歧义要求选择。
完整表格分页20条，显示全部候选、选中数量、可导入/问题数量。行内选择PM；可对明确勾选的候选批量选择PM但不默认选择操作者。
内容或勾选改变立即失效预览 token。预检后展示逐行问题；确认前二次提示所选条数；不能静默跳过所选异常行。409 要重新预览；提交期间禁用改动/重复点击；重试同一次确认保留幂等键。
成功展示真实项目链接，不清空未完成候选，不伪装部分成功。

## 现有页面适配
详情/历史/报价只读投影处理无需求和申请；历史页 application=None；来源区显示历史导入证据；项目预检识别历史来源而非误报缺需求。
阶段只显示真实证据；无立项/试标/报价资料显示“历史资料未提供”，不能将导入标为审批成功。保留现有暂停/恢复、维护、改派、人员和出勤规则；其他财务能力仍按现有条件，不伪造历史金额。

## 验收
模型约束、旧流程不变、PMO/普通PM权限、PM失效、缺工号、同名不同人、客户失效、批内与数据库编号/名称冲突、139条完整分页、15暂缓、token篡改/过期/跨账号、预览失效、确认重放/并发/审计回滚。
导入后主库列表/筛选/详情/历史/编辑、PM本人可见及其他PM不可见、按源编号出勤匹配；无伪造需求/申请/试标/报价；历史阶段文案。
所有数据库测试使用隔离 PostgreSQL 18；不得对业务库执行 migrate 或 seed。契约生成、静态、类型、定向Pytest/Vitest和Playwright后再报告。
