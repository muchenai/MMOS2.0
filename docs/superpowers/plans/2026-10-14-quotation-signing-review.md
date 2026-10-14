# 字节客户报价审核与签单凭证开发计划

> 按用户已确认的设计，在当前会话逐项实施；不自动提交或推送。用户后续明确授权跳过备份并部署本地原库，该部署已执行。

**目标：** 字节客户报价审核通过前，必须确认签单并提供确认时间和真实附件，同时整理报价审核详情页。

**架构：** `annotation` 拥有客户审核策略、报价审核字段和事务；`integration` 提供 SIGNING 用途的受控上传、预览、下载。审核字段保存在当轮报价，事件与业务审计保留快照，不回填已通过报价。

**技术栈：** Django Ninja / ORM / PostgreSQL 18；React / TypeScript / Ant Design；生成 OpenAPI 客户端。

## 约束与设计

- 客户主数据使用显式 `requires_quotation_signing` 标记，不按名称模糊匹配。客户管理员可维护；本地发布时按已核实的客户编码 KH000001、KH000002 单独确认配置，不将环境特定数据硬编码进通用迁移。
- 审核通过时：确认结果必须 CONFIRMED，确认时间必须含时区，签单凭证必须 READY、同项目、SIGNING 用途且存储对象存在。AIDP 项目 ID / 子项目 ID 选填，最多 200 字。
- 本期一个签单凭证附件，可替换未提交的选择；通过后冻结。支持已有上传允许的图片、PDF、DOCX、XLSX；图片/PDF 受控预览，其他下载。
- 退回只要求退回原因，不要求签单材料；无客户签单策略的报价流程不变。不扩大报价编辑权，不允许自审。
- 审核和待办入口调用同一业务服务，版本冲突与事务回滚不得留下半成品。
- 已通过报价不追加必填要求；审核快照记录当时策略，不因后续客户配置变化改写历史。

## 实施清单

- [x] 1. 隔离工作区、安装锁定依赖，运行报价/文件基线测试。
- [x] 2. 新增 `tests/test_quotation_signing.py`：缺材料拒绝、真实上传通过、退回、待办防绕过、权限、存储缺失、事务回滚。先观察失败。
- [x] 3. 修改 `models/partners.py`、`models/quotations.py`，新增迁移；`quotation_schemas.py` 与 `quotation_reviews.py` 负责校验，`quotation_queries.py` / `quotations.py` 输出与审计快照。
- [x] 4. 扩展 `file_access.py` 和 `integration/file_api.py`、`use_cases/controlled_files.py`：独立 SIGNING 权限及安全预览；保留原文件安全校验。
- [x] 5. 扩展客户维护策略输入输出；客户普通编辑省略策略时必须保留当前策略。
- [x] 6. 生成契约与客户端；前端先写审核交互失败测试，然后修改 `QuotationActions.tsx`、新增签单展示组件、调整 `QuotationDrawer.tsx` 和 `quotations.css`。待办复用相同审核组件。
- [x] 7. 执行 Ruff、Pytest、Django check / 迁移漂移、前端 lint / typecheck / Vitest / build、真实 HTTP Playwright 合成闭环；检查差异及权限边界。全量后端首次发现的三项失败已修复，最终相关 307 项复测通过；不将未重跑的后端全量宣称全绿。
- [x] 8. 更新操作与部署说明；原库已执行 0049 迁移，字节客户策略已配置，真实 TOS 外部验收不冒充完成。

## 关键验收

`APPROVE + CONFIRMED + 带时区时间 + 同项目真实凭证` 成功，缺一项拒绝；无策略客户原流程通过；RETURN 不被材料阻挡；自审/越权拒绝；待办不能绕过；审核失败保持报价、项目、待办、事件原样；只读历史可查可下载，敏感存储键不暴露。

实施结果见 [验收记录](../reports/2026-10-14-quotation-signing-review.md)。
