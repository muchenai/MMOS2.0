# 招聘提报上线与迁移说明

依据：`docs/superpowers/specs/2026-11-11-recruitment-request-design.md`（飞书文档第12版及用户补充）。

## 交付与开启边界
代码增加统一招聘提报、招聘经理审批、HR分配与改派、版本历史、外部回写任务。既有 RecruitmentDemand 保留查询及历史回调能力，不改写旧表。

本次开发不自动升级业务库、不自动增加用户权限、不关闭飞书旧入口、不发送真实招聘提报或通知。

## 配置
- ERP 新增招聘需求只走统一提报表单，不需要切换开关。试标、执行的旧建单和旧执行重试接口不再提供；项目历史列表仍可查询执行招聘需求，已有招聘到位回调仍可办理。
- `RECRUITMENT_MANAGER_POSITION_ID`：组织目录中招聘经理职位稳定ID。开发机只读核验为35，其他环境必须复核。
- `RECRUITMENT_HR_DEPARTMENT_ID`：人才开发部稳定ID。开发机只读核验为7，其他环境必须复核。
- `RECRUITMENT_CONDITIONAL_DEPARTMENT_IDS`：JSON名称到稳定ID映射，明确开发部、AI数据交付中心、IT部。无配置时仅接受唯一有效同名目录项，不作模糊匹配。
- 工作地点暂使用需求文档已核对的8项来源清单。现有系统没有独立工作地点主表，不能假称已接入主表；后续可换为统一地点目录。
- `FEISHU_RECRUITMENT_WRITE_ENABLED` 默认false；接入验收后启用真实写入及失败通知。
- `FEISHU_RECRUITMENT_TENANT_KEY` 必须在已有租户白名单中。
- `FEISHU_RECRUITMENT_BASE_ID`、`FEISHU_RECRUITMENT_TABLE_ID` 配置招聘回写目标 Base 和表，切换目标时必须先核对字段 ID、类型和 HR 应用权限。
- 复用 HR 应用配置和该应用的人员映射；不使用项目应用的open_id。

角色权限目录新增：查看招聘提报、提交招聘提报、审批招聘提报、分配招聘HR、重试招聘回写。职位仅决定招聘经理资格，部门仅决定HR候选，均不自动授予操作权限。需要管理员在现有角色配置中显式分配。

## 任务与故障
运行 HR worker，由唯一的 Celery Beat 每 60 秒执行 `modules.hr.tasks.maintain_recruitment_requests_task`。若部署使用 `backend.json` 覆盖 `CELERY_BEAT_SCHEDULE`，须核对最终生效的排程中有且只有一个 `recruitment-maintenance` 对应任务。该任务结束到期需求；外部回写开启时还会恢复待投递任务、标记中断的未知结果并补发失败通知。维护常驻不等于开启真实飞书写入。未知新增结果不会盲目重发。暂停、取消和试标失败不会单独终止招聘。

首次发送保存UUIDv4请求标识，使用相同目标表创建；已知record_id改派只修改HR和同步标识。每次发送前检查最新字段类型和选项，防止接口自动新增未知选项。身份使用稳定人员映射，不按姓名匹配身份。

## 一次性历史迁移
迁移飞书原表时，先关闭外部旧表单的新增入口并冻结提报写入，再导出原表。保留原表及既有后续招聘操作，不能删除底表。以原record_id为唯一键准备已核对清单，完整保存原始姓名/部门/岗位快照；不得按姓名自动关联人员、伪造历史审批，或将历史记录重新投递。

命令默认预检，无 `--apply` 不写库：

```powershell
python manage.py import_recruitment_history reviewed-manifest.json --actor <有效超级管理员用户ID>
python manage.py import_recruitment_history reviewed-manifest.json --actor <有效超级管理员用户ID> --apply
```

manifest为JSON数组，每项至少包含：
- `record_id`、`external_number`、`source_status`（原表待处理/进行中/已完成）、带时区的 `submitted_at`。
- 明确核对的 `applicant_user_id`、`applicant_person_id`、`department_id`、`position_id`。
- `ownership_type`（PROJECT或DEPARTMENT）、`ownership_id`、可空`hr_person_id`及`hr_snapshot`。
- `business_status`（经上线清单核对的ACTIVE/ENDED）、`migration_note`（历史状态核对说明）。原表“待处理”不自动推断成审批通过。
- `snapshot`：与招聘详情相同的完整表单form、申请人/部门/岗位/归属名称及稳定ID、地点和审核人来源快照。

不存在的人员或项目、缺失映射、缺失必填来源内容必须在预检清单显示原因，不能用当前任职覆盖历史。重复record_id只复用已有记录，不再次创建或发送。不自动推断原表状态与新审批状态，迁移清单必须完成核对。

历史迁移验收顺序：隔离库迁移演练 → 角色与目录预检 → 测试账号提交/审批/分配/改派 → 指定飞书记录真实回写与通知 → 冻结外部旧表单 → 历史预检/迁移/数量核对。空库无需导入；两种部署都需验证统一入口与唯一 Beat 的有效排程。
