# MMOS 人事审批全流程权限核对清单


> 当前状态（11:39 真实复核）：approval:approval.list:readonly 与 approval:instance 均已生效，合计 18 项；后续实例/任务查询成功。以下 11:33 缺项表是历史发现，不需要再次申请。尚缺的个人信息变更表单编号不是已证实的权限缺口。最新证据见[七类目录证据](C:/MMOS2.0/docs/project-progress-evidence/2026-11-18-feishu-hr-definition-catalog-d4ffb108.json)。


日期：2026-11-18。用途：供现有 HR 飞书应用管理员核对配置，供全栈据此实现权限校验。范围为读取八类人事审批、在 MMOS 发起与处理、附件、结果同步及已确认的人员资料应用；不扩大到全部人事或薪资平台管理权限。



2026-11-18 11:33 补充真实核验：直接使用 HR 应用调用官方认证接口，不传 scope 过滤条件，取得当前生效的全部 16 项应用身份权限。以下明确区分已生效、缺少和配置待验证；没有修改应用授权或办理审批。



## 11:33 发现、11:39 已补齐的两项



| 缺少权限 | 对应业务 | 判断依据 |

| --- | --- | --- |

| approval:approval.list:readonly | 查询审批列表，支持申请记录及待办查询方案 | 生效权限清单中没有；此前实际查询接口返回 99991672 指明缺少此权限 |

| approval:instance | 从 MMOS 发起飞书审批 | 生效权限中既没有该权限，也没有可替代它的 approval:approval；官方创建实例接口要求二者之一。未执行真实提单测试 |



已生效且本方案可复用：approval:approval:readonly、approval:definition、contact:contact.base:readonly、contact:user.base:readonly、contact:user.employee:readonly、contact:user.employee_id:readonly、contact:user.employee_number:read、base:field:read、bitable:app:readonly、im:message:send_as_bot。完整 16 项见证据文件。同意/驳回接口接受现有 approval:approval:readonly，不需重复开通 approval:task；这只是接口权限覆盖，不代表任何员工都具备办理资格。



审批事件是否已配置、各定义是否订阅、人员和表格的实际访问范围，需要另行核验，不能从 scope 清单推断。剩余五类定义未读取；如发现新外部来源，再以具体接口验证补缺，不预先申请一批假定权限。



证据：[当前权限原始核验结果（已去除凭证）](C:/MMOS2.0/docs/project-progress-evidence/2026-11-18-feishu-hr-effective-scopes-d4ffb108.json)。依据：[官方认证接口与 scope 返回规则](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/authentication-management/access-token/tenant_access_token.md)。



## 一 审批核心权限



以下组合覆盖目前选定的原生审批接口、附件上传和状态事件；按当前已获授权核对后补缺。接口文档列出的多个 scope 通常满足其中一个即可，不要求全部叠加。



| 权限代码 | 业务作用 | 当前证据与约束 |

| --- | --- | --- |

| approval:approval.list:readonly | 查询审批实例列表和任务索引，定位来源并支持查询视角 | 本轮明确缺少；并非一个能按截图分类直接列出所有空白表单的接口，仍需遵守必要过滤条件 |

| approval:approval:readonly | 读取定义及实例详情、审批附件上传、审批状态事件；官方同意/驳回接口也接受此权限 | 11:33 已确认生效，名称为访问审批应用；虽然代码含 readonly，它不是纯只读权限，必须按实际可执行操作管理 |

| approval:definition | 给 HR 应用订阅指定审批定义，接收这些定义的事件；也可读取定义 | 11:33 实际生效权限已确认；尚未写入或重新核验各定义订阅配置；该权限还包含定义管理能力，MMOS 只用于已确认定义的读取和订阅 |

| approval:instance | 创建审批实例，读取与撤回符合条件的申请 | 确认缺少，需新增以支持创建；未执行真实创建/撤回 |



同意/驳回也可使用细粒度 approval:task。由于上述方案为附件上传和事件已保留 approval:approval:readonly，而同意/驳回接口接受这一权限，不必为了同一端点重复加 approval:task。若后续选择不同权限组合，再按端点重新计算最小集合。不默认申请范围更大的 approval:approval。



依据：[定义读取](https://open.feishu.cn/document/server-docs/approval-v4/approval/get.md)、[实例创建](https://open.feishu.cn/document/server-docs/approval-v4/instance/create.md)、[同意](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/reference/approval-v4/task/approve.md)、[驳回](https://open.feishu.cn/document/server-docs/approval-v4/task/reject.md)、[撤回](https://open.feishu.cn/document/server-docs/approval-v4/instance/cancel.md)、[列表查询](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/reference/approval-v4/instance/query.md)、[上传附件](https://open.feishu.cn/document/ukTMukTMukTM/uUDOyUjL1gjM14SN4ITN.md)、[订阅指定定义](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/reference/approval-v4/approval/subscribe.md)。



## 二 人员身份与部门



| 权限代码 | 用途与申请条件 |

| --- | --- |

| contact:contact.base:readonly | 调用通讯录基础读取接口 |

| contact:user.base:readonly | 取得必要的姓名等基本信息，显示发起人和审批人 |

| contact:user.employee:readonly | 取得员工编号及激活、离职等雇佣状态；当前项目身份适配器使用这些字段 |

| contact:user.employee_id:readonly | 取得或使用租户内 user_id，衔接登录应用与 HR 应用的身份映射；不是员工编号的同义权限 |

| contact:user.department:readonly | 需要实时读取人员部门、直属上级时核对 |

| contact:department.base:readonly | 需要实时读取部门名称时核对 |

| contact:department.organize:readonly | 确实需要上级部门、组织层级时再核对 |



如果仅需员工编号且不需状态，可选择更窄的 contact:user.employee_number:read；当前适配器还检查激活/离职等状态，不能用它直接替代全部 employee 权限。已有覆盖权限时不重复申请。



只核对本次业务所需人员与部门范围。不同应用的 open_id 不可直接互用，继续沿已验证稳定身份和员工编号映射；不按姓名兜底绑定。手机号、邮箱、性别、证件等权限不因审批办理自动追加。



依据：[读取用户及字段权限](https://open.feishu.cn/document/server-docs/contact-v3/user/get.md)、[读取部门及字段权限](https://open.feishu.cn/document/server-docs/contact-v3/department/get.md)。



## 三 按实际功能需要的权限



| 场景 | 权限/配置 | 边界 |

| --- | --- | --- |

| 读取审批引用的多维表格字段、选项及必要记录 | base:field:read、base:record:retrieve；已有 bitable:app:readonly 能覆盖时不重复申请 | 还需把应用加入对应表格并授予必要数据范围；不默认申请表格写入、删除 |

| 从引用表格或云文档下载素材 | docs:document.media:download，或已有文档/多维表格只读权限覆盖 | 按实际文件来源及文档访问/下载权限核对；不把它当作所有审批附件统一必需权限，不申请整个云盘管理 |

| 由 MMOS 额外发送催办、完成或失败提醒 | im:message:send_as_bot | 可选；复用飞书自身审批通知时不需要重复发送。接收人须在应用可用范围，群通知另需机器人在群中 |

| 自动停用或移除企业飞书账号 | 独立账号管理专题，按确定的实际接口核对 | 项目账号/SSO 与 HR 应用边界不同；不因为做审批就给 HR 机器人全量通讯录写权限，执行另有业务授权及生效条件 |



依据：[表格字段](https://open.feishu.cn/document/server-docs/docs/bitable-v1/app-table-field/list.md)、[记录查询](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/reference/bitable-v1/app-table-record/search.md)、[素材下载](https://open.feishu.cn/document/server-docs/docs/drive-v1/media/download.md)、[机器人通知](https://open.feishu.cn/document/server-docs/im-v1/message/create.md)。



## 四 权限以外必须配置的事项



- 事件订阅：审批实例状态 approval_instance、任务状态 approval_task、定义更新 approval.approval.updated_v4；按实际选用能力配置，并按定义 Code 为 HR 应用订阅。复用项目 SDK 长连接，保持回读确认和失败补偿。

- 数据范围：应用可用范围、通讯录读取范围、表格/文件授权范围分别配置。查得到某张表单，不证明应用可读取所有员工、所有表格和附件。

- 审批资格：员工能发起哪些定义、当前谁是审批人由飞书有效规则决定。MMOS 还要检查发起、办理、人员范围和敏感字段权限，机器人接口权限不代替这些校验。

- 发布生效：需要审核的权限按租户要求审批、发布版本后生效；免审权限可能立即生效。配置完成后重新验证实际接口，不只检查勾选状态。



审批结果更新 MMOS 资料，走 MMOS 的 HR/payroll 服务与业务权限，不因此需要飞书薪资管理或多维表格写权限。除非另有明确反向写回需求，飞书来源保持读取。



依据：[审批事件与能力](https://open.feishu.cn/document/server-docs/approval-v4/approval-overview.md)、[权限申请说明](https://open.feishu.cn/document/faq/trouble-shooting/how-to-fix-the-99991672-error)。



## 五 尚不能靠加权限解决的问题



转正、岗位变动的现有定义使用多维表格引用组。官方创建审批实例接口列明不支持 mutableGroup；即使应用权限全部开通，也不能据此认定能原样在 MMOS 发起。需继续验证受支持的方案，并明确哪些表单/节点必须调整或另行处理。不得静默修改飞书模板或用新建替代流程绕过此限制。



依据：[控件支持范围](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/reference/approval-v4/instance/approval-instance-form-control-parameters.md)、[真实字段读取报告](C:/MMOS2.0/docs/plans/2026-11-18-feishu-hr-live-fields.md)。



## 核验范围与下一步



本次对照官方接口、现有模块、已保存的机器人读取证据及 11:33 新取得的实际生效权限清单，没有更改应用权限、发送通知、发起/处理审批或运行新业务代码。项目代码参考 C:/MMOS-HR-PR / codex/hr-changes / d4ffb108f329cc2054c692a62cd300eed0c2c06a 及其上未提交状态；不沿用历史手册作为当前授权已生效的证明。



管理员只需按当前核验结果补齐 approval:approval.list:readonly 和 approval:instance，已有能力不重复申请。当前最先阻塞列表查询的是前者，后者用于 MMOS 发起。技术负责人随后验证只读能力及剩余定义；有业务写入影响的真实测试单、审批操作、人员生效按确认的测试范围单独执行。全栈依据确认后的表单能力和接口约束实现，不把应用权限开通当作功能验收完成。
