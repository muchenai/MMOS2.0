# 项目文档统一保存与预览优化 Implementation Plan

**Goal:** 一个维护文档弹窗、一次保存管理文档和产出来源，保存/取消后不因待办路由刷新重复打开。
**Architecture:** annotation新增统一命令，复用产出来源外部校验租约，在最终事务内发布双表和审计；前端共享来源编辑器支持统一提交。预览表格使用组件自身CSS。
**Tech Stack:** Django Ninja/ORM、React19、Ant Design、生成API Client，无新依赖。
**Spec:** 用户在本线程确认的三点优化方案；保留权限、真实文件上传、绑定唯一性、异步启动与不自动同步规则。

## 约束及接口
- 隔离分支codex/unified-startup-documents，基点66dba97；不改主工作区11项未提交变更、不提交合并部署。
- POST /api/v1/annotation-projects/projects/{project_id}/startup/documents
- 输入StartupDocumentsInput：version:int>0、idempotency_key:str、management_url:str|null（null为不修改）、output:OutputConfigurationInput|null（null为不修改）。空管理链接不可清除；产出停用仍走原独立停用入口，统一表单不隐式停用。
- 返回ProjectStartupOut，包含保存后的资料、项目状态、缺项和启动衔接状态；产出只读权限不扩大。
- 双项业务数据同事务写入；外部读取不持数据库锁；失效租约/版本/权限冲突回滚。失败允许留下未发布version0校验占位，不算有效配置。
- 一次幂等键绑定同一请求；成功重试不重复发布版本、审计或启动。单项变更只校验该项写权限，保持另一项不变。
- 自动打开由项目详情父组件消费一次，并在项目/路由入口变化时重置；权限失效仍清空敏感数据。
- 原有未提交默认工作表功能不在本次分支，合并时需协调，不能用旧文件覆盖。

## Task 1：后端统一事务（主代理）
- [x] tests/test_startup_documents.py先写失败：双项保存、外部失败管理链接不写、最终事务失败回滚、重放、冲突、权限、单项维护。
- [x] project_startup_documents.py公开用例 + startup_schemas/api/services接线；产出save_output_source增加内部事务钩子，管理链接提取共享持久化方法；不复制飞书适配器。
- [x] 契约生成、隔离DB相关pytest、Django check/迁移漂移、Ruff。

Task 1 完成：99项相关后端通过。审查发现最终授权必须保持结构锁→Project锁顺序，以及首次检查后并发同键请求完成必须返回成功重放；均已新增先失败再通过测试，独立复核通过。

## Task 2：前端统一弹窗和预览（前端实现代理）
- [x] 测试先覆盖一次提交、保存后关闭、父刷新不重复打开、错误保留输入、部分权限和预览映射行为。
- [x] ProjectDocuments统一保存至上述API；OutputSourceForm支持外部表单控制/提交组合，复用文件上传/校验/映射，删除嵌入场景独立保存按钮。非嵌入入口保持原功能。
- [x] ProjectDetail消费自动打开意图，避免reload清空子树后重新打开。取消有修改确认；失败保留输入；成功只刷新一次，待办同步更新。
- [x] 960px自适应弹窗、固定底部操作区、标题分区和内联字段预览表（系统字段/来源列/状态），异常优先，已匹配项可展开，局部滚动，无嵌套弹窗。使用既有Pearl Blue变量。
- [x] 相关Vitest/TypeScript/ESLint和模拟接口浏览器桌面/390px验收。

## Task 3：整合与独立审查
- [x] 验证上传仍调用原API并发送真实multipart文件，测试拦截响应；取消无保存、权限撤销清空、异步启动失败不要求重填。
- [x] 专项审查新事务钩子、安全边界和弹窗生命周期，修复明确问题；只跑受影响回归，不跑无关全量。
- [x] 更新运行说明，清楚说明未提交、未部署和主工作区重叠改动。

Task 2/3：前端相关51项、模拟接口Chromium3项通过。独立审查补修归一化dirty、未保存草稿禁止流程重试、can_view_output门禁，全部复核resolved。权限投影修改后相关后端44项再次通过。静态检查、构建、契约检查通过；无迁移。临时浏览器服务关闭，生产服务不变。
