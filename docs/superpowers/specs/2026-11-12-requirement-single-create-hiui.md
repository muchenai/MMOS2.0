# 创建需求：单次提交与 HiUI 页面

> 历史记录：页面技术选型已被同日的 Ant Design 改造取代，HiUI 接入已移除。下述单步创建、权限及幂等规则继续有效；HiUI 工具命令不再适用。

## 已确认范围

用户确认一次创建完成完整校验，并明确要求使用 hiui-page-workflow 重设计创建需求页。本次是“存量页面保持 Ant Design”约定的单页例外；列表和详情仍使用原组件体系。

- requirementGate: requirements-confirmed；generationInputGate: confirmed。依据为本会话已确认的五项方案及随后指定 HiUI 重设计。
- 页型：full-page-edit；workflow level：standard-e2e；UX 模式：ux-standard。
- 页面：/requirements/new，既有 BusinessPages 注册入口，按需加载 src/pages/requirement-create。
- 页面提示词：使用 HiUI 官方全页编辑壳，白色主体、单一表单滚动区、固定底部取消/创建按钮；保留原始需求识别和全部现有字段，分组呈现，不增添说明段落。桌面三列，窄屏一列。
- 角色：有创建权限即可完成创建，无须提交权限；无详情阅读权的用户在成功页结束，可继续创建或返回有权访问的入口。

## 核心规则

创建接口单事务执行全部校验并保存 AVAILABLE；截止时间已过、重名、非法字段均不留草稿。计价方式可留空。只对 ACTIVE / DRAFT / INCOMPLETE 的非历史需求在保存时转 AVAILABLE；OFFLINE 和已承接状态保持原有生命周期。

创建 DTO 单独增加可选 idempotency_key（旧客户端兼容）；前端每次新表单生成安全随机请求标识，网络失败重试保持同一个 key，明确的参数冲突允许修改后重试。后端保存 actor+key 唯一标识及规范化请求指纹，在当前权限检查之后、重名检查之前处理重放；同 key 不同正文返回 409。更新 DTO 不接收创建 key。采用既有结构事务锁和数据库唯一约束防止重复创建。

旧 submit API 保留兼容：已 AVAILABLE 且未过期时返回当前记录，不重复状态变更；界面移除“提交校验”。新增迁移 annotation.0127_requirement_creation_idempotency，禁止在运行库自行执行。

## 工程和交付约束

已运行官方 planner，plan / facts / currentExecutionState 均 ready，canStartImplementation=true。从官方 full-page-edit 生成后替换业务槽位；页面壳、Form bridge、formScrollBody 和 inlineEditFooter 保留。独立 slot gate 验证通过。未启用 usage telemetry。

HiUI 受管提交工具原先会把普通字段校验失败抛为未处理 Promise；本地 resolve-form-data 只捕获已知 TypeError("Validation Error")，保留字段提示，未知异常不吞掉。同样修正在源材料中保留。自定义 Form validator 必须调用 callback；HiUI 5 的包装器不透传 Promise 返回值。已通过真实 Chrome 空表单→纠错→创建验证。

## P0 / P1 验证

- P0：创建权限单独足够；前端不调用第二次 submit。
- P0：无效表单不请求；重名保留输入并可纠正；网络失败保留请求标识并可重试。
- P0：后端校验失败不写入，同 key 重放不重复，权限撤销后拒绝重放。
- P0：原文识别不覆盖已填字段，客户必须唯一匹配；人数等可选字段保持类型语义。
- P1：窄屏改为单列，固定底栏可见、无页面水平溢出。
- P1：创建权限但无列表权限时，面包屑仍显示创建需求，返回不访问无权列表。

浏览器证据使用合成接口，不代表真实飞书或共享运行库验收；后端使用独立临时 PostgreSQL / Redis 做真实服务测试。未提交、合并或部署，不修改刚清空的本地业务数据库。

## 截图证据

本工作区 .tmp/requirement-before-desktop.png 为原页面基线；.tmp/requirement-after-desktop.png、.tmp/requirement-after-mobile.png 为新页面。截图为本地验证产物，不提交合成业务数据。桌面视口 1440×1000，移动视口 390×844。

## 风险与边界

HiUI 的 schema 依赖带来较大的创建页独立资源块，已使用路由懒加载隔离；存量列表与详情不静态导入新页。官方依赖仍有既有 source map / 大块提示，不宣称零告警。本次是结构化 UX 检查，不是完整 formal UX 审查，未生成 docx。

## 最终验证记录

- Backend：62 个定向用例分批验证通过；新增单步创建、幂等重放、权限撤销、草稿保存、下线状态保护共 7 项最后复验通过。Django check、Migration 漂移检查通过，临时测试服务已清理。
- Frontend：147 个定向断言通过。首次合跑暴露试标测试把招聘 options 请求错误模拟成试标详情的未处理异常；修正该测试的接口夹具后，所在权限测试文件 28 项复验通过且无未处理异常。没有修改试标业务代码。
- ESLint workspace 检查、TypeScript、生产构建、Ruff 定向检查、git diff --check 通过；OpenAPI 与 API Client 已重新生成。未执行完整远端 CI。
- Chrome：2 条合成桌面/窄屏流程通过，覆盖空表单、重名纠正、成功落点、原文识别保留手填值、人数/兼职类型与网络重试。uxGate.evidenceStatus=ready；P0/P1 已闭环。页面 slot gate 和项目 preflight 通过。
- 报告等级：standard-e2e / ux-standard；没有进行 formal-e2e 或生成 docx；HiUI 默认 telemetry 关闭，没有上传。

合并前审查：改为共享 createIdempotencyKey（getRandomValues）兼容局域网 HTTP；浏览器用例禁用 randomUUID 后复验 2 项通过。统一 Python 静态检查、ESLint workspace、TypeScript 通过。pnpm verify:static 聚合入口受宿主默认 pnpm 11 / Node 24 干扰，使用固定 Node 22 / pnpm 10 和现有 Python 环境分别执行相同检查入口，没有修改检查规则。
