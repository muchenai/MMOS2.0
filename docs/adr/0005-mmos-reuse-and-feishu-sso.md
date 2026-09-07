# ADR-0005：MMOS 复用边界与飞书 SSO 首期接入

日期：2026-09-07。状态：已采纳；真实飞书租户联调待完成。

## 决策

复用 MMOS 的信息架构、视觉规律和安全场景，不移植其 Fastify/MySQL 运行时。
当前保持 React + Ant Design、Django 模块化单体、PostgreSQL 18、Session/CSRF。
不增加独立 Agent 服务、BPMN、事件总线或人员/薪资业务模型。

复用来源是本机 `D:/project/mmos/demo` 的代码与工作区；部分来源尚未提交，
因此这里是独立适配实现，不能视为与 MMOS 某个发布版本完全相同。
没有复制 MMOS 的密钥、数据库、Session、真实员工信息或薪资规则。

## 实施顺序与范围

1. 工程基线提交 `f4ae95f`：保留重构前可回溯快照，不包含已有业务数据库文档和截图。
2. `packages/ui`：管理端导航框架、主题、列表/详情/筛选容器、六类页面状态。
3. 管理端飞书登录页、会话加载/重试/退出/失效处理、安全审计列表。
4. Django OAuth state + PKCE、工号授权匹配、身份绑定、Session/CSRF、安全事件。
5. 通讯录只读快照预检、审计本人/全量数据范围、Assistant 禁止导入其他模块 Model 的回归检查。

第 5 步不是生产通讯录同步：没有创建同步调度、离职事件订阅或自动人员变更服务。
人员字段和生命周期审批仍需确认，不能把外部列表缺失直接解释为离职。

## 身份与权限

员工不注册 ERP 账号，不设置 ERP 密码。但 Django 内部必须有技术用户，承载
Session、权限与审计主体，这与“员工无需账号密码”并不矛盾。

- `iam.User`：内部技术主体，新增 `auth_version` 用于会话撤销。
- `iam.LoginGrant`：首期最小访问授权名单；不是人员主库。由可信运维命令预开通。
- `iam.FeishuIdentity`：应用、租户、open_id 的不可抢占绑定；分别保存 union_id、user_id 和 employee_no。
- `iam.OAuthAttempt`：仅保存 state 哈希、浏览器会话哈希、短期 PKCE verifier、过期及消费时间。
- `audit.AuditEvent`：追加安全事件，保存稳定动作/结果码，不保存上游响应和令牌。

首次登录按允许租户内的员工编号匹配已有授权；找不到直接拒绝，不按姓名、手机号、邮箱兜底。
再次登录同时验证已有绑定，换 open_id 或发生工号归属冲突时拒绝自动迁移。
实习转全职不需要换登录绑定；工作号、员工编号和飞书标识不能互换。
人员主库落地后应由明确的服务与 Migration 接管授权来源，不维护两套“员工事实”。

## 安全取舍

使用数据库行锁单次消费 OAuth state，并绑定发起浏览器；失败交换同样消费 state。
成功登录轮换 Session key，不保存飞书 access/refresh token；默认会话有效期 8 小时。
业务 API 和 Django admin 都验证有效飞书绑定及访问授权，密码 Session 不构成旁路。
每次业务请求复查授权和 `auth_version`，避免仅在登录时判断权限。

当前审计范围：有 `audit.view_auditevent` 才能访问；默认只能看自己的动作，
额外有 `audit.view_all_audit_events` 才能看全部。范围过滤在 count/分页之前完成。
这只是可复用模式，不代表公司、部门、项目、薪资全量数据权限已经实现。
没有敏感导出接口，未开放 Agent 写能力。

OAuth code/state 不进入应用访问日志；上游 HTTP 日志降为 WARNING。
生产反向代理、网关、错误采集、APM 仍需统一排除 callback 查询参数，不能只依赖应用日志过滤。
部署默认配置用于本地演示，生产必须独立密钥、HTTPS、Secure Cookie 和准确可信域名。

## 验收方式

后端使用 PostgreSQL 的测试数据库验证绑定、唯一约束、回调、CSRF、撤销和范围过滤。
飞书 HTTP 单元测试使用 `httpx.MockTransport`，不访问真实员工通讯录。
前端单测和合成会话 E2E 验证界面；E2E 另有真实匿名 API 检查。
真实 OAuth 授权、租户通讯录字段权限、生产回调与离职事件必须另行联调。
