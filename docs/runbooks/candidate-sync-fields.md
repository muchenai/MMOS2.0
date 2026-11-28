# 候选人库来源字段映射

本映射对应 2.8.0 §6.1、§6.4 和 2.14.0 第 4 章。字段 ID 与类型来自 2026-11-27 的飞书候选人库只读核验，来源记录以 `record_id` 去重。完整映射保存在 `deploy/config/candidate-fields.json`，包含 65 项历史基线及新增的“创建时间”。下表列出业务中明确使用的 40 项。同步配置采用 `mapping_version: 2`。升级现有环境时，将完整 JSON 写入私有 `FEISHU_CANDIDATE_SYNC_SOURCE.fields` 并提高映射版本，保留该环境原有的来源、编号和项目范围配置。

| 本地键 | 来源字段 | 字段 ID | 类型 |
| --- | --- | --- | ---: |
| name | 姓名 | `fldaKJzZAk` | 1 |
| recruitment_number | 招聘入职编号 | `fldhDTv78Z` | 1 |
| email | 邮箱 | `fldclOyZ54` | 1 |
| phone | 联系方式 | `fldMlqtVfZ` | 13 |
| school | 学校 | `fldQ0noe0Q` | 1 |
| major | 专业 | `fldifD8pHj` | 1 |
| institution_level | 院校等级 | `fldy40AJs0` | 3 |
| graduation_year | 毕业年限 | `fld3LqdDlS` | 3 |
| education | 学历 | `fldaCfbV8d` | 3 |
| source | 来源 | `fldn7i52w6` | 1 |
| role | 应聘岗位 | `fld2txCfob` | 3 |
| capability_direction | 能力方向 | `fldvzWLsRJ` | 19 |
| training_plan | 培养计划 | `fldRjh8qGm` | 3 |
| personnel_type | 人员类型 | `fldmbJxz04` | 3 |
| training_location | 培训地点 | `fldkHlheXF` | 3 |
| project | 需求项目 | `fldxUVnt3y` | 3 |
| project_rank | 项目段位 | `fldsmVZ3mt` | 19 |
| project_owner | 项目负责人 | `fld7tFGCSh` | 19 |
| recruiter | 招聘联络人 | `fld5Og2bhR` | 3 |
| recruiter_backup | 招聘联络人-备用 | `fldgFD7KZS` | 3 |
| recruiter_work_no | 联络人工作号 | `fld6rxpUhj` | 19 |
| remark | 备注 | `fldXWQH4qm` | 1 |
| recruitment_date | 招聘日期 | `flddXzxik2` | 5 |
| arrival_date | 人员到岗日期 | `fldPd4UkQ3` | 5 |
| actual_arrival | 实际到岗情况 | `fldycwmetD` | 3 |
| first_day_status | 第一天状态 | `fldVDAEfgP` | 3 |
| training_result | 培训结果评定 | `fldrrMcgZH` | 3 |
| source_subsidy_days | 培训补贴发放天数（项目经理填写） | `fldKpd9wNm` | 2 |
| resume_attachment | 简历附件 | `fldPzCOSU0` | 17 |
| english | 英语能力 | `fld38GpaHB` | 3 |
| minor_language_levels | 小语种等级水平（多选） | `fld4KHSlJ0` | 4 |
| minor_certificate | 小语种等级水平证书 | `fld9PmTzUQ` | 17 |
| written_test | 笔试结果 | `fldnIChC0j` | 17 |
| source_status | 状态 | `fldGceff2K` | 3 |
| department | 部门 | `fldxBB0CIy` | 19 |
| interview_registration | 面试登记 | `fldTZqyTlM` | 21 |
| internal_referral | 是否内推 | `fldaf5LnU2` | 3 |
| group_link | 群链接补充 | `fldZjcOvlp` | 19 |
| personal_feishu_account | 个人飞书账号 | `fldYqsK0ro` | 11 |
| work_location | 工作地点 | `fldWPLwHYE` | 3 |

`training_result` 表示培训结果评定。旧配置键 `second_day_status` 在读取时投影为 `training_result`，已有 JSON 数据无需删改或重建表。两种键不能同时配置。

Lookup 与公式按返回类型解析，人员保留稳定 ID 与名称，多选保留数组，附件保留文件标识及名称、类型、大小，关联记录保留 record_id 列表，数字 0 会保留。临时下载 URL 不入库。对无法解析的记录保留失败回执，正常记录继续处理。原表中的副本、邮箱 (1)、进入offer审批 (1)、tx、父记录从映射中排除。按钮字段保留定义及空值，不产生按钮操作。

本地 `Candidate.details` 保存培训评定、补贴和入职办理事实，来源快照保存在 `CandidateSourceRecord.snapshot`。来源同步只更新允许接收的来源资料，本地培训结果、补贴和入职关联由原服务维护。列表使用本地当前结果，详情可查看来源原值。来源为空时，已保存的有效业务资料可继续展示。

姓名进入 `/hr/candidates/{id}`。详情按基础信息、应聘与项目、教育履历、能力资料、招聘跟进、培训记录、入职摘要展示。打开详情按已知来源 record_id 读取一条记录，不执行全表回填。读取失败显示已保存资料及失败状态。来源项目或部门变化时，项目范围用户保留上次获授权资料，交人事核对。

附件须同时具备候选人范围及资料核对权限。下载经同一候选人的受保护接口重新检查来源文件标识，不直接返回飞书临时 URL 或文件 Token。薪资来源值另需薪资查看权限。读取前后均检查当前授权，来源资料不建立登录身份或主库关联。

本次没有新增数据库字段，迁移漂移检查仍为交付必检项。来源快照开始保存数组和附件元数据后，旧版详情 DTO 的 `dict[str, str | None]` 无法读取完整新快照。回退时须保留本次受权限控制的读取兼容层，或先停用候选详情入口后再回退旧后端，并核对授权过滤与响应类型。候选、编号库存、来源快照和本地办理事实均应保留。映射更换后旧任务因配置摘要变化而停止，按新配置提交任务。
