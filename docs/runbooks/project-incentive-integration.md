# 项目专项激励审批接入

定义固定为原生“项目专项激励方案审批”（`3F3054C4-7F77-4C43-BA19-7D9C83726514`），不使用“特殊激励申报”替代。飞书负责审批，MMOS 仅归档最终通过且未撤销的方案，不发起二次审批、不计算或发放激励。

## 来源与发布边界

2026-11-04 已通过用户身份读取定义，并通过运行环境项目应用只读验证租户、定义、实例详情及两类必填附件下载。样本仍为 PENDING，尚无真实最终通过事件归档验收。此前“账号不可见”的记录已过时。开发未修改业务库、启用订阅或执行历史补采。

| 字段 | 控件 ID | 用途 |
|---|---|---|
| 项目名称（与立项名称一致） | widget17707719352180001 | 精确关联项目 |
| 执行开始日期 | widget17707719524170001 | 方案日期，不覆盖项目启动日期 |
| 激励考核细则 | widget17707145473960001 | 必填附件组 rules |
| 理论利润率测算表 | widget17707146027640001 | 必填敏感附件组 financial |
| 附件 | widget17907533177550001 | 选填敏感附件组 supplemental，可整列缺省 |

真实附件控件为 attachmentV2，value 为临时 HTTPS 地址列表，ext 为文件名文本。不同文件可能共用 `/space/api/box/stream/download/authcode/` 路径，不能按去掉查询参数后的路径去重。按组和位置保留槽位，用重新读取的内容校验和区分文件版本；临时地址不返回浏览器或写入普通日志。

## 归档与关联

- 审批中、拒绝等状态不新建方案；已归档来源后来撤销时保留历史并停用当前附件入口。
- 每个来源实例独立保存，不覆盖其他方案、不自动传播到父子项目。
- 当前项目无独立公司字段。只有来源公司是唯一启用公司时才自动或人工关联；多公司进入明确异常，不能由当前 PM 公司推断项目归属。
- 名称沿用项目主库完整名称归一规则，唯一匹配后固定项目 ID，项目改名不重新挂接。未匹配进入异常列表，人工关联要求独立权限、对象范围、版本与幂等校验，并记录审计。
- 历史由新增迁移设置不可变保护，跨模块写入只经 annotation/services.py。暂停采集不删除已归档事实，来源身份或租户不一致不能靠缓存放行。

## 权限与页面

五项新权限均为显式授权，历史 PMO 大权限不会自动获得：

- annotation.view_project_incentive_plans：本人/全部，与项目查看范围相交。
- annotation.view_project_incentive_sensitive_attachments：本人/全部，叠加方案查看和项目范围。
- annotation.link_project_incentive_plans：异常关联，另有来源公司及目标项目校验。
- integration.manage_project_incentive_sync：来源配置、历史预览及确认。
- integration.retry_project_incentive_sync：显式重试失败任务。

项目详情“文档与附件”提供列表和详情抽屉。局部激励 403 不影响原管理文档编辑；敏感附件在后端过滤，下载受控接口重新授权，文件不公开。查看飞书原单要求敏感权限，因为原单包含完整表单，飞书继续执行自身权限校验。

“项目配置 → 激励审批同步”提供来源、异常关联、任务重试、历史补采；拥有该模块独立权限即可进入，不依赖自动建群权限。

## 运行与恢复

使用项目应用，独立于 HR 和财务监听。专用命令为 `python manage.py listen_feishu_project_incentives --check`，正式监听去掉 --check；检查不等于已完成真实订阅验收。

`PROJECT_INCENTIVE_SYNC_ENABLED` 与 `PROJECT_INCENTIVE_LIVE_VERIFIED` 默认 false。后者代表部署人员已完成真实应用验证，不是自动探测结论。页面新增来源默认停用。

Beat 每 600 秒运行 recover-project-incentive-approvals。审批列表按创建时间查询，每段最多 10 小时；已发现的未通过实例单独保留并复查，不随游标前移丢失。有限重试、租约续期、任务令牌和配置版本检查防止旧工作覆盖新结果。附件失败保留明确原因；成功文件校验后复用存储，失效工作新生成的临时文件清理。

历史补采先预览日期范围和实例数，再确认排队。预览数量不是通过方案数，每个实例仍核验最终状态；单次最多 31 天、1000 实例为运行保护，不是审批业务规则。附件默认每文件 100 MiB、每组 100 个，超限明确失败；配置项为 PROJECT_INCENTIVE_MAX_ATTACHMENT_BYTES 与 PROJECT_INCENTIVE_MAX_FILES_PER_GROUP。附件域名只允许 PROJECT_INCENTIVE_ATTACHMENT_HOSTS 中已核实的精确主机，默认 internal-api-drive-stream.feishu.cn。

单文件读取使用 PROJECT_INCENTIVE_ATTACHMENT_READ_SECONDS 墙钟预算，默认 60 秒、允许 1—180 秒，避免持续慢流量无限占用 Worker；文件批次之间在当前任务令牌下续租，过期或被替换的任务不能自行夺回租约。预览默认有效期为 24 小时，过期后需重新预览。

## 上线顺序

1. 备份业务库、私有配置和 Beat 状态，完成新增迁移图后再运行新代码。
2. 对齐 Web/Worker/Beat 的项目应用、租户、存储和版本；通过现有 Compose 为专用监听安排运行和重启策略。
3. 限定队列部署必须将 process_project_incentive_job_task、preview_project_incentive_backfill_task、recover_project_incentive_jobs_task 路由到实际消费队列，并将新增计划纳入实际 Beat 设置，不能只更新网页。
4. 核实飞书应用事件和目标定义订阅，完成真实已通过实例及受控下载验收后，启用部署开关、授予权限并启用来源。历史单据另走预览确认。
5. 验证重复事件、多方案、多附件、项目改名、关联失败、部分附件失败、权限撤销与 Worker 恢复。配置成功不能冒充同步成功。

官方协议：[实例详情](https://open.feishu.cn/document/server-docs/approval-v4/instance/get)、[批量实例 ID](https://open.feishu.cn/document/server-docs/approval-v4/instance/list)、[审批跳转](https://open.feishu.cn/document/applink-protocol/supported-protocol/open-an-approval-page?lang=zh-CN)。
