# 人员调配上线与验收手册

适用版本为 MMOS 2.12.0。换项、借调、调休和历史补办已在隔离环境走通。生产放行仍取决于旧业务清点、人员与产出来源、真实身份及消息、核算核对和指定提交 CI。下文的角色与截图均来自合成环境。

## 切换前的只读预检

1. 在授权的 PostgreSQL 18 一致性备份恢复库中，从 `apps/erp-server` 运行以下命令，输出文件写入受控目录。保留备份标识、提取时间、执行人、应用版本、文件摘要和各来源条数。比较原库相同截点的记录数。文件含内部人员和项目编号，按原数据权限传阅。

   ```sh
   uv run python manage.py preview_personnel_scheduling > scheduling-preview.jsonl
   ```

2. 确认退出码为 0，末行包含 `record_count`、`finished_at`，且计数等于其前的数据行数。无末行的部分输出作废。命令在同一 PostgreSQL 可重复读、只读事务中逐表流式读取，只输出白名单字段。空表不能证明旧系统没有待办。该命令无应用模式。
3. 用下表按来源逐条对账。每人有多条项目关系时逐条保留。名单中出现内部人员只证明成员身份，不能据此建立全职分类、管理人期间或追溯生效日。

| 预检类别或另取来源 | 可以保留的事实 | 放行前缺少的证据与处置 |
| --- | --- | --- |
| MEMBERSHIP_FACT | ProjectMember 的人员或外部主体、项目、状态及加入退出时间 | 无项目、身份未对应、归属有争议或业务日期未知时单列。外部主体留在原系统。每条关系与实际项目核对 |
| TRIAL_RECOMMENDATION_ONLY、TRIAL_CANDIDATE_ONLY | 试标推荐请求的池、结果、候选来源及原请求关联 | IDLE 与 OTHER_PROJECT 都只是试标候选来源。旧全职公开池需另取发布日期、可用日、撤回及承接证据 |
| RETAIN_TRIAL_RESULT | 原试标借调 ID、人员、试标、来源、原状态、记录版本、处理时间和已关联成员 | PENDING 保持待处理，原 APPROVED 等结果保留在试标业务。核对真实双方、区间及审批凭证后才可引用历史依据 |
| BOOKED_BEFORE_RETURN | 某人有已确认或借调中的未归还借调，而开始日不早于它的待确认／已确认借调或长期使用已经存在；行内含后续安排的人员、类型、状态、项目、管理 PM、起止日、版本，以及挡住它的借调 `blocking_loan_ids` | 2026-11-28 起归还前不能再预订此人。逐条与借入方、提人方核对：由借入方先归还在前的借调，或由提人方取消后续安排后重新申请。不处理时，已确认的后续安排到开始或生效日会停在 BLOCKED（`AWAITING_RETURN`）；归还日与后续借调重叠时返回 `FOLLOWING_PLAN_EXISTS`，须先取消后续安排 |
| 旧跨线审批、历史换项、实习调休 | 需业务方交付原始清单，保留实例 ID、原状态、原责任人、实际批准时间、区间及恢复依据 | 当前无完整权威导出。逐项交接未完成事项，原 PM 身份或有效期无法证明时留待核实，禁止生成同意或用系统时间代填批准日 |

4. 给每一行候选绑定来源系统、表、主键及版本或快照、稳定人员和项目编号、原状态、业务日起止、真实操作时间、核验人和证据。分别记录“仅保留原事实”“可由业务方确认”“待核实原因”。从来源总数核平到各分类总数，避免同一源版本重复处理。当前没有针对未知旧表的导入器。
5. 对证据完整的初始名单，由有权 PM 或已授权 PMO 通过 `annotation.services.confirm_personnel_roster` 分人确认。调用方不再传入人员类型，期间类型由人员主库员工类型映射得出，并另存 `hr_employment_type` 证据；员工类型未对应时期间记为待核实，员工类型修正前不能办理当前安排。保留来源与首次确认截点，不向前补造期间。历史回填必须先审查实际导出、字段映射及逐人处理清单，再在副本演练可重放的迁移，记录源记录、目标记录、幂等键、失败原因和复核人。演练核平才可申请生产执行。缺失分类、历史原 PM 或业务日的行保持待核实。

## 来源、权限与历史核对

1. 在“项目中心 → 产出收集”明确项目、子表/视图或上传文件，预览列名、身份、确认状态、日期与出勤工时单位，保存后记录来源版本。按业务日抽取有效、未确认、缺失、重复、更正和撤回样本。以本次人员调配实际消费的字段及样本复核。[来源配置](output-source-onboarding.md) · [同步与核实删除](output-collection.md)
2. 业务日按 Asia/Shanghai。只有唯一人员绑定、有效来源、状态为“已确认”且工时为正，才计入有效出勤。3 小时保持 3 小时。零、空、负数、未确认及未经核实的缺行均不能触发自动恢复。按同一来源和修订复检，保留原版及更正链。多项目同日合计超过 8 小时提醒双方各自复核原项目，保留各项目原工时。
3. 取有权威来源的全职和两类实习人员样本。以人员管理期间和项目 PM 期间两份证据定位业务日责任人。普通确认重查当前原 PM 或该项目有权 PA，历史补办按当时 PM 核实，后任不因接任取得历史同意权。PA 代办记录本人及所代表 PM，操作成功后知会 PM。
4. LEAVING 停止新增安排，生效前再验生命周期。允许撤销、归还及有证据的历史补办。普通目标排除终态（含交付完成）及已完成最终验收的项目，判定无需开票完成。左侧项目栏和已释放全职的目标项目栏只列未结束项目；用已结束项目核对其不在栏内，其遗留人员仍在“全部项目”中由原 PM 或该项目 PA 办理，项目结束不自动释放人员。历史补办保留当时实际项目，即使当前已结束，也不得重开当前在项关系。
5. 已生效换项及实习恢复的详情单独显示生效业务日出勤核实。可见范围无有效出勤时标“待核实”，实际项目与计划不同时显示可见项目与差异。不据此认定缺勤、撤销安排、改写工时或新增催办。
6. 获取记录业务日的初始名单、有效工时和调休半开区间供核算核对。借调结束日属于借调期，提取恢复日不属于调休期。按 PM 月表中可见的提报行和当前有效行编号人工核对。仅有部分月表读取权限时，空列表也须人工复核；只有全量读者的空结果才表示该人、项目和月份没有相应的出勤依据。查旧单时使用受限归档的迁入对照清单，不把旧编号当作新行编号。已结算差异由核算责任人复核。真实薪资及结算验证需核算方提供样本及签认。[PM 月度出勤](attendance-pm-month.md)

## 切换、监控与恢复

1. 在维护窗口冻结人员调配入口及对应调度，记录在途请求、计划版本、待确认与补办数、待发送通知和源水位。备份并验证可恢复性，保留旧系统实例及只读清单。先在备份库完整运行迁移图、检查并重跑预检，核对初始人员期间、成员数、调休日期及未完成审批。生产变更由获授权的值班人员执行。
2. API、worker、Beat 使用同一版本与数据库；确认 PostgreSQL、Redis、单一 Beat 可用，再放行业务入口。用 `docker compose -f deploy/compose/compose.yaml ps` 核对 `erp-server`、`celery-worker`、`celery-beat`。在部署环境查看这些服务日志，确认 `recover-personnel-schedules` 周期入队，worker 消费并落库。当前扫描间隔 60 秒。
3. 先用有权和无权代表账号核对项目范围、只读界面及已知 ID 的拒绝，再选获准业务样本从两个待办入口走通“原 PM 确认”和“实际用人 PM 补办”。关闭页面等到期，重开对照安排版本、成员关系、工时与通知。
4. 执行表 `PersonnelScheduleExecution` 以操作、对象、版本定位。COMPLETE/STALE 的重投无业务效果，BLOCKED 查看原因并恢复权限、身份或项目条件。FAILED 按真实失败数最多自动尝试 4 次，达到上限后保留记录，值班人员按错误码定位业务或技术原因，复核后制定修复方案。禁止清库重跑或直接改版本跳过冲突。
5. 消息使用事务提交后的事件，分收件人持久化。核对 `FEISHU_REDIRECT_URI` 的 ERP HTTPS 域名、允许租户的人员绑定和应用消息授权。查看事件 ID、收件人、状态、尝试次数与错误码。自动投递最多 4 次。修复投递原因、取得发信授权后，仅对选定通知执行 `annotation.services.deliver_personnel_notice(notice_id, manual_retry=True)`；复查同一事件、人员和业务版本。已发送记录重放跳过，失败不能回滚业务。通知中心未读与飞书外发送达分别核对。[飞书 SSO](feishu-sso.md)
6. 原有试标外部收件箱遇到调休冲突返回 409 并记录失败，同一 event_key 重放返回原结果。恢复后仅上游使用新 event_key 对仍 PENDING 的申请作出决定才能重新处理。[试标资源接入](trial-resource-integration.md)
7. 若身份越权、日期或归属错位、预检数量无法核平，停止新办理及对应任务消费，保存版本、事件键、来源修订与错误码，清点已提交事务、在途消息、已外发通知及其他模块写入。尚未开放写入时按维护方案恢复已演练的备份和匹配代码。开放写入后先在副本重放并逐笔对账，保留原始历史，通过有审计的更正处理有效业务。整库恢复须协调同期其他写入和外部送达，独立审批后执行。回退后重新核对权限、区间、通知与待办数量再放行。

## 隔离环境实测

使用 ChatGPT 内置浏览器、真实 HTTP、隔离 PostgreSQL 18、Redis、Celery worker 和 Beat，七个合成账号覆盖六类角色，三个项目、28 名合成人员。测试登录只在隔离环境建立会话。以下链接仅含合成界面截图。

- PM2 申请 QA-001 换项，授权 PA 从确认入口同意。关闭页面后 Beat 执行，原关系退出、目标关系生效，重开可查。[确认](evidence/personnel-scheduling/transfer-confirmed.jpg) · [生效](evidence/personnel-scheduling/transfer-active.jpg)
- QA-002 借调未填截止日时阻止提交。PA 确认后，PM2 提前归还，原项目及管理关系保留。[归还结果](evidence/personnel-scheduling/loan-returned.jpg)
- QA-026 当日调休进入实习池，PM2 直接提取并独占，到期恢复到目标项目。[已提取](evidence/personnel-scheduling/intern-claimed.jpg) · [已恢复](evidence/personnel-scheduling/intern-resumed.jpg)
- 实际用人 PM2 从补办入口提交 QA-024 历史借调，待办持续到 PM1 确认。关闭对应缺流程事项，双项目工时提醒仍在。[补办后列表](evidence/personnel-scheduling/backfill-closed-warning-retained.jpg)
- PMO、人事仅查详情，未授权人员直达已知编号被拒并清除资料。真实 PA 和代表 PM 分列，隔离飞书凭据为空，通知显示失败 4 次。原页查询、页码和详情在改期后保留。[无权详情](evidence/personnel-scheduling/unauthorized-detail.jpg) · [通知状态](evidence/personnel-scheduling/pa-notice-fixed.jpg) · [改期返回](evidence/personnel-scheduling/detail-refresh-preserved.jpg) · [工时证据](evidence/personnel-scheduling/hours-evidence-version.jpg)
- 对侧独立授权的 PA 仅见乙项目，QA-025 历史换项仅可查看详情或取消，无原 PM 确认动作。该 PA 可在乙项目打开 QA-027 的提取表单，取消后无提交。[对侧 PA 范围](evidence/personnel-scheduling/receiving-pa-scope.jpg)
- 三档宽度下页面均无文档级横向溢出。805px 统计卡分两行，项目选择区折叠在表格上方。[1440px](evidence/personnel-scheduling/layout-1440.jpg) · [805px](evidence/personnel-scheduling/layout-805.jpg) · [390px](evidence/personnel-scheduling/layout-390.jpg)

## 第 13 章验收对照

01–50 为本手册按原项目符号顺序编排的编号。“通过”限所列本地范围；组合场景仍缺关键证据时记“不通过”。表内英文用例为 pytest 函数去掉 `test_` 的名称，可在 [后端专项](../../apps/erp-server/src/modules/annotation/tests/) 搜索。界面单测见 [人员调配前端](../../apps/web-admin/src/features/personnel-scheduling/)。浏览器证据对应上一节。[需求第 13 章](https://zx6w57w0j34.feishu.cn/docx/Ky8Jd8gqAo9vMTxpIZMcsx9rn4d#doxcnZN7bTu7nZ4AbBQAzd4dNXb)

| 编号 | 验收事项 | 本地结论 | 已验证的依据或剩余核对 |
| --- | --- | --- | --- |
| 01 | 角色、项目、人员类型及产出样本准备 | 不通过 | IAB 有六类角色、三项目及两侧独立授权 PA，`future_rest_keeps_projects_until_due_and_snapshots_former_pm` 参数化两类实习。真实来源样本矩阵及完整跨线旧审批样本待补。[对侧 PA 范围](evidence/personnel-scheduling/receiving-pa-scope.jpg) |
| 02 | 预释放、改期和撤回保留原关系、申请与成本 | 通过 | `release_operations_preserve_payroll_cost_and_membership` 验证发布、改期、撤回全过程，原成员、WORK 和管理期间不变，申请仍 PENDING，SQL 无薪资或成本表写入。 |
| 03 | 跨 PM 同线跨线路由、历史按期间 | 通过 | IAB 换项仅经原方一次确认；`confirmation_todos_share_actual_actor_scope`、`historical_loan_uses_business_date_pm_evidence_and_real_confirmation_time` 核对实时及历史责任侧。 |
| 04 | 同 PM 内部换项直办 | 通过 | `same_pm_transfer_requires_withdrawing_own_release` 验证撤回本人发布后申请直接 CONFIRMED，省去对方确认。 |
| 05 | 换项和借调多人分别同意、拒绝、异常 | 通过 | `batch_decisions_apply_approval_rejection_and_keep_invalid_row_pending` 对换项、借调各建三个有权处理的请求，同批同意、带原因拒绝、缺原因失败，失败人保持待确认。 |
| 06 | 按日换项、未确认及缺产出 | 通过 | IAB 换项按期生效，QA-001 详情保留“生效中”，生效日出勤独立“待核实”。`effective_plan_detail_checks_actual_day_without_creating_todos` 通过真实 HTTP 核对缺行、3 小时有效出勤及更正，未增待办或通知。[详情](evidence/personnel-scheduling/activation-output-unverified.jpg) |
| 07 | 改日期或项目、告知原 PM、失败保留计划 | 通过 | `changed_transfer_notifies_origin_and_invalid_change_preserves_plan` 实测原 PM 通知含前后日期，无效改期后状态、日期、版本和通知数保持；`changed_plan_invalidates_old_task_and_cancel_releases_pool` 覆盖跨目标改期及旧任务。 |
| 08 | 生效前取消、幂等与代办知会 | 通过 | `changed_plan_invalidates_old_task_and_cancel_releases_pool`、`due_task_racing_with_change_or_cancel_applies_at_most_one_transition`；PA 审计及补发见 `pa_notice_failure_retry_deduplicates_without_business_replay`。 |
| 09 | 取消后仅恢复有效预释放及其他确认安排 | 通过 | `cancel_transfer_respects_source_release_and_returned_loan`（2026-11-28 按归还前禁止预订改写）：同人有已确认借调时确认换项返回 `LOAN_NOT_RETURNED`，申请保持待确认且版本不变；归还后才可确认。取消换项不改动已归还借调，归还当日仍不可领取，次日仅未撤回的原发布恢复可见。 |
| 10 | PA 范围、原 PM 变更、历史处理及只读 | 通过 | `pa_cannot_confirm_for_another_project_of_the_same_pm`、`original_pm_change_rechecks_replay_and_activation`、`historical_cancel_uses_verifiable_requesting_side`；IAB 未授权直达及人事/PMO 只读。 |
| 11 | 5h+3h 支援、缺流程补办 | 通过 | `same_day_loan_return_preserves_original_ownership_and_hours` 验证原管理及两个项目工时，`historical_submission_stays_open_until_reviewed` 验证无覆盖事项。 |
| 12 | 双项目 4+4、8+8、重复同步 | 通过 | `cross_project_hours_are_reviewed_by_each_side` 覆盖 4+4、8+8、5+4 与单项目 9 小时。双项目合计超 8 小时仅各自提醒复核。IAB 可见本人项目 5 小时证据。 |
| 13 | 到期未接收、原项目结束、原 PM 与协调提醒 | 通过 | `release_due_without_live_project_notifies_original_and_coordinator` 验证无活跃项目时两侧提醒，维持预释放，不自动调休或另挂项目。`ended_projects_keep_leftover_people_for_the_original_pm`（2026-12-01）验证项目结束后接口标为已结束，原 PM 在全部项目中仍可看到并办理遗留人员；页面单测“项目栏只列未结束项目，已结束项目上的遗留人员仍在全部项目中由原 PM 办理”核对栏内不列出且代表原项目 PM 办理。 |
| 14 | 当天/未来调休及核算区间 | 通过 | IAB 当天入池，`future_rest_keeps_projects_until_due_and_snapshots_former_pm` 对比到期前后所有成员，`attendance_projection_references_submitted_and_effective_rows_without_writing` 检查核算输入投影。 |
| 15 | 公共池直提、未来独占、结束项目拒领 | 通过 | IAB 公共池直接提取与恢复；`claim_blocks_pool_immediately_and_resumes_only_on_due_date`、`ended_target_claim_failure_preserves_pool_for_another_pm` 验证未来独占与结束项目失败后其他有效项目仍可领。 |
| 16 | 调休含首不含恢复日，同日办理为零日 | 通过 | `claim_blocks_pool_immediately_and_resumes_only_on_due_date` 核对 ends_before；`same_day_roster_rest_and_resume_preserves_period_without_rest_days` 验证零日。 |
| 17 | 19 日有效出勤提前原 21 日计划 | 通过 | `late_partial_hours_supersede_claim_then_revision_restores_plan` 验证实际恢复日及释放原占用；`correction_notifies_claim_pm_and_coordinator_with_actual_day` 核对通知业务日。 |
| 18 | 新一段调休需另办 | 通过 | `late_partial_hours_supersede_claim_then_revision_restores_plan` 断言只有原段；`late_output_only_corrects_its_rest_with_different_pm_or_no_claim` 显式另办第二段调休。 |
| 19 | 晚到 3 小时出勤、保留实际工时、重放 | 通过 | `late_partial_hours_supersede_claim_then_revision_restores_plan`、`verified_source_deletion_preserves_proof_and_withdrawal_job` 保留同一证据、3 小时及修订。 |
| 20 | 开始前、开始日与上一段出勤隔离 | 通过 | `attendance_before_start_does_not_cancel_or_shorten_rest` 验证调休前的有效出勤不取消计划；`late_output_only_corrects_its_rest_with_different_pm_or_no_claim` 分别覆盖前一段及新段开始日。 |
| 21 | 未提取或不同 PM 出勤实际恢复 | 通过 | `late_output_only_corrects_its_rest_with_different_pm_or_no_claim` 断言实际日期、解除原提取占用及归属不被覆盖。 |
| 22 | 实际项目不同、同 PM 另一项目、无产出 | 通过 | `same_pm_other_project_attendance_preserves_actual_project_and_plan_difference` 校验调休与提取详情的恢复日、实际项目差异及原工时；`effective_plan_detail_checks_actual_day_without_creating_todos` 验证恢复后的无产出状态。 |
| 23 | 来源更正留旧版、已结算差异人工复核 | 不通过 | `verified_source_deletion_preserves_proof_and_withdrawal_job` 留证，`attendance_projection_references_submitted_and_effective_rows_without_writing` 核对出勤行。已结算金额与人工复核需核算方签认。 |
| 24 | 双 PM 独占、取消修改生效并发、部分成功 | 通过 | `two_pms_only_one_claims_same_rest`、`due_task_racing_with_change_or_cancel_applies_at_most_one_transition`、`batch_retry_and_individual_rollback` 分别覆盖竞争与逐人回滚。 |
| 25 | 各类 PA 代办知会、收件人及失败补发 | 通过 | `each_pa_action_notifies_the_represented_pm_once` 逐类复投办理事件校验代表 PM、操作者、人员、业务日和入口。`current_project_roles_receive_one_resume_without_confirm_rights`、`manual_notice_redelivery_after_retry_limit_only_resends_notice` 验证实际恢复收件人及补发。 |
| 26 | 分池、跨页选择、前 PM 快照、敏感资料 | 通过 | IAB 跨页勾选及无权直达；`future_rest_keeps_projects_until_due_and_snapshots_former_pm`、`personal_warning_visibility_query_count_is_bounded`、`session_and_project_boundaries` 校验快照和授权边界。 |
| 27 | 旧池和未完成审批原始证据、多项目、未知 | 不通过 | `legacy_preflight_reports_only_source_facts_in_read_only_snapshot` 验证只读保留。缺旧公开池、历史调休和未结跨线审批权威导出，待逐条核平并批准迁移。 |
| 28 | 借调含首尾、次日无覆盖、不换管理 PM | 通过 | `same_day_loan_return_preserves_original_ownership_and_hours` 验证待确认不占用、归还当日覆盖、次日无覆盖，管理 PM 与成员关系不变；`database_rejects_overlaps_with_executed_loans` 保留计划区间的数据库底线。2026-11-28 起到期不自动结束：`unreturned_loan_blocks_every_new_booking` 验证计划区间重叠返回 `SECONDMENT_OVERLAP`，截止日后未归还的短期或长期申请返回 `LOAN_NOT_RETURNED`，归还后可再办理。 |
| 29 | 提前还当日计入、次日缺流程、PA 留痕 | 通过 | `early_return_frees_only_following_dates`，IAB QA-002 提前还及 PM1 查看原 PM 侧通知/PA 留痕，缺流程走实际用人 PM 补办。 |
| 30 | 到期独立于产出、晚执行、重放与早还竞争 | 通过 | 2026-11-28 起到期改为提醒、须主动归还。`overdue_loan_stays_held_and_reminds_borrowing_side_once` 验证截止日当天到期任务返回 `NOT_DUE`，次日起返回 BLOCKED（`RETURN_REQUIRED`），借调保持借调中并继续占用，提醒借入 PM 和借入项目 PA 一次，重放不再发现任务。`overdue_return_and_reminder_concurrently_produce_one_terminal_event` 以两个真实 PostgreSQL 连接在屏障处同时发起超期归还与到期提醒，只有一个 `loan_returned`、没有 `loan_ended`，版本只增加一次。`borrowing_side_returns_overdue_loan_and_original_pm_cannot` 验证借入 PM 或其 PA 可超期归还，原 PM 返回 FORBIDDEN；`legacy_following_booking_waits_for_return`、`preflight_lists_bookings_made_before_return` 覆盖存量后续安排。 |
| 31 | 未发布人员从异常直接补办 | 通过 | `historical_submission_stays_open_until_reviewed` 对换项与借调从产出直接开案并申请；IAB QA-024 未补预释放。 |
| 32 | 待办归实际用人 PM，保留原归属 | 通过 | `business_date_pm_can_read_own_historical_exception_after_reassignment`；IAB PM2 由补办入口提交，PM1 从确认入口办理。 |
| 33 | 仅同人、项目、日及已同意流程覆盖 | 通过 | `historical_loan_requires_evidence_for_this_person_project_and_day`、`pending_transfer_does_not_cover_new_management_period`、`early_return_frees_only_following_dates` 及 `historical_submission_stays_open_until_reviewed` 核对证据、状态与历史区间。 |
| 34 | 再同步关联原案、部分/全部关闭 | 通过 | `partial_backfill_preserves_case_id_and_uncovered_detail`、`historical_submission_stays_open_until_reviewed`；IAB 提交后待确认，批准后关闭对应事项。 |
| 35 | 历史换项双日期及后续有效关系 | 通过 | `transfer_backfill_preserves_later_effective_work_and_management` 与 `historical_loan_uses_business_date_pm_evidence_and_real_confirmation_time` 核对有效期间及真实操作时间。 |
| 36 | 人员及项目 PM 双期间未知留待核实 | 通过 | `historical_loan_cannot_fill_project_pm_gap_with_current_pm`、`pending_transfer_does_not_cover_new_management_period`。 |
| 37 | 异常不强改归属/工时、不阻采集核算 | 通过 | `publication_commits_while_observation_confirms_case` 验证采集并发发布；`same_day_loan_return_preserves_original_ownership_and_hours` 及只读出勤投影覆盖事实与核算输入。 |
| 38 | 全职补办与实习直提、出勤恢复独立 | 通过 | IAB 全职补办及实习直接提取，`late_partial_hours_supersede_claim_then_revision_restores_plan` 验证出勤触发。 |
| 39 | 当前项目、PA 目标、公共资源与角色限制 | 通过 | `pool_is_independent_of_target_and_matches_search`、`session_and_project_boundaries`；IAB PM2 选目标仍见公共人选，PA 限源项目，无权角色直达拒绝。 |
| 40 | 能力任一、字段交集、实习日期/前 PM 及重置 | 不通过 | 已批准能力标签、学历、专业三个筛选字段待权威来源后实施；本轮不满足原条款全项。保留现有真实来源筛选。 |
| 41 | 多行姓名/编号搜索、取消、分页与空错 | 通过 | `pool_is_independent_of_target_and_matches_search`，页面单测“只读空结果保留页签”与“权限更改后隐藏旧详情并显示查询失败”；IAB 取消两行关键词仍显示原 24 行。 |
| 42 | 跨页全选、筛选变化清空、已占用不可领 | 通过 | IAB QA-012 翻页保留，换 QA-003 搜索清空，服务端全选只有一人；`reserved_intern_visible_without_any_repeat_claim` 与页面“全选查询范围的对象后修改搜索会清空勾选”。 |
| 43 | 本人已发布仅撤回、已申请保留、内部调配 | 通过 | `same_pm_transfer_requires_withdrawing_own_release`、`withdraw_keeps_application_and_rejection_requires_reason`，页面“从已释放全职详情成功取消预计释放后收起抽屉并保留当前查询”（2026-11-28 随待分配人员页拆分改名）。 |
| 44 | 拖已选组或未选人仅预填、取消及权限一致 | 通过 | 2026-11-19 在 IAB 原生拖动 QA-003/004 已选组至乙项目，表单预填两人及目标；改选 QA-004/005 后拖未选 QA-003，仅预填 QA-003。两次均取消，未办理。修复项目文字阻挡原生落点及拖动提示换行引起目标位移；组件用例同时验证取消零提交及目标权限。见下方拖动截图。 |
| 45 | 表单按方式展示、截止日与非法输入 | 通过 | IAB 核对普通换项和借调必填日期；QA-025 切为正式换项后隐藏借调截止日，提交后核实截止为 11 月 19 日，归还日为空。[补办正式换项](evidence/personnel-scheduling/backfill-transfer-no-return.jpg) 组件单测验证核实截止只取所选出勤最晚日，补办换项请求省略归还日。仅选 19 日而开始于 20 日、同时选择 18 日和 20 日而开始于 19 日，均提示开始日期不能晚于任一所选出勤日期，保留表单和勾选且没有提交请求。`historical_transfer_payload_verifies_selected_days_without_loan_end` 通过真实 HTTP 校验证据区间。 |
| 46 | 状态可操作范围、结束项目历史补办 | 通过 | `pending_requester_cancellation_is_idempotent_and_ends_confirmation`、`changed_plan_invalidates_old_task_and_cancel_releases_pool`、`historical_submission_stays_open_until_reviewed` 和 `final_acceptance_blocks_activation_even_without_invoicing`；IAB 提前归还终态可查。2026-12-01 补充：`workspace_marks_only_unfinished_projects_as_current` 覆盖五种终态及已最终验收项目不列为未结束、不作为目标；`ended_target_refuses_transfer_request` 验证关闭与交付完成项目作为长期使用目标返回 `PROJECT_INELIGIBLE`；页面单测核对链接选中的已结束项目标注“已结束”，记录页项目筛选单列“已结束项目”分组且仍可查历史。 |
| 47 | 双击幂等、部分成功、旧版本校验 | 通过 | 页面单测“办理前列出跨页人员，双击只发送一次并分别展示每人结果”；`batch_retry_and_individual_rollback`、`stale_arrangement_returns_observed_version_on_replay`。 |
| 48 | 双待办定位、部分及全部关闭、不可重审 | 通过 | IAB 确认入口和补办入口，提交后移除重复办理动作；`partial_backfill_preserves_case_id_and_uncovered_detail`、`backfill_only_offers_verified_projects_and_stops_after_request`。 |
| 49 | 详情返回、双日期、更正明细、撤权及失败显示 | 通过 | IAB 第 2 页详情改期保留查询、查看证据版及无权阻断。前端单测“逐行区分未提交、待确认、已替代和已解决并显示更正依据”，历史双日期见条 35。 |
| 50 | 离线生效到期、真实对接验收 | 不通过 | IAB 关页后真实 Beat 生效，`overdue_loan_stays_held_and_reminds_borrowing_side_once` 验证当前借调到期只提醒不结束，`same_day_confirmed_work_can_be_backfilled_after_leaving` 验证历史补办借调仍按截止日结束。真实 SSO、飞书送达、生产产出和核算端到端仍待联调。 |

本表共 50 项，45 项通过、5 项不通过。页面对齐后前端最终本地回归覆盖人员调配、待办、面包屑与 App，8 个文件、139 项通过。测试使用替身的集成点按上表另行核对。

2026-11-19 页面局部对齐：申请表合并人员与申请类型，并前置原 PM → 用人 PM；调休表新增原开始日、实际/计划恢复日、调休日数、历史 PM 与有权查看的接收安排。项目编号取实际字段，未结束期间不显示零天。筛选带可见标题，新增已发布可用计划快捷入口，批量动作按真实授权显示和禁用。只读 PMO 无办理按钮或拖动手柄。1440px 与 805px 已在 IAB 检查，805px 无文档级横向溢出。

证据：[申请桌面](evidence/personnel-scheduling/aligned-requests-1440.jpg) · [申请窄屏](evidence/personnel-scheduling/aligned-requests-805.jpg) · [调休同日恢复 0 天](evidence/personnel-scheduling/aligned-rests-1440.jpg) · [在项桌面](evidence/personnel-scheduling/aligned-roster-1440.jpg) · [在项窄屏](evidence/personnel-scheduling/aligned-roster-805.jpg) · [已选组拖动](evidence/personnel-scheduling/drag-selected-group.jpg) · [未选单人拖动](evidence/personnel-scheduling/drag-unselected-person.jpg)。本轮只读投影相关后端 95 项通过；Ruff、Django check、迁移漂移、前端 ESLint/TypeScript/构建、完整静态入口均通过，独立重新生成的三个契约文件摘要一致。本轮增量审查通过；未执行生产变更或指定提交的完整远端 CI。

Windows 缺少 `uv.exe`，`pnpm contracts:check` 退出 1。已用隔离容器内的 `uv` 执行同一导出脚本，并用项目锁定的 `openapi-typescript` 重新生成客户端类型。OpenAPI、客户端类型和 CLI 清单的 SHA-256 均与工作区文件一致。

## 整体审查补充

整分支审查发现的三项问题已修复并复核：

- 调休生效时复核已经处理过的有效出勤，避免“先同步出勤、后办理调休”造成错误入池。覆盖当天和延迟执行两种顺序，重复执行不重复更正或通知。
- 同一 PM 对本人已发布人员发起借调时，后端要求先撤回发布；无论是否传入发布 ID 都不能绕过。撤回后仍可内部调配。
- 申请列表显示“原 PM → 用人 PM”。原 PM 取申请保存的身份，不随项目现任 PM 变化；缺失时显示待核实。新增响应字段允许省略或为 null，兼容旧调用者。

四条后端回归在修复前失败，修复后相关五个测试文件共 185 项通过。负责人投影的 HTTP 测试文件在最终契约下 18 项通过；内置浏览器已核对普通及历史换项、借调的双方 PM 展示。以上测试范围有交集，不合并累加。

最终改动后，全仓 `pnpm verify:static`、Web TypeScript、`pnpm build:web`、Django check、迁移漂移检查均通过。API 契约重新生成后，独立导出与生成的三份文件摘要一致。整分支代码审查通过；本地专项结果不代表全仓测试或远端 CI 全部通过。

## 2026-11-28 在项人员与待分配人员拆分

业务口径见[领域文档 2026-11-28 用户确认](../domain/personnel-scheduling.md#2026-11-28-用户确认)。

- 页面：“在项人员”保留人员列表、申请与审批、调休记录、产出核实与补办、通知与日志；“待分配人员”只保留调休实习生和已释放全职。旧的待分配人员记录链接（含 `arrangement_id`、`case_id` 或记录类 `view`）替换跳转到在项人员对应页签。已释放全职只显示一个“提到我的项目”入口，在弹窗中选择长期或短期使用，分别提交原有的 `transfer`、`loan` 命令，后端接口不变。
- 短期使用：到期不自动结束，借入行显示“已到期待归还”和“归还”按钮，待办增加“短期使用待归还”。上线前按本手册预检中的 `BOOKED_BEFORE_RETURN` 清点存量后续安排。
- 本地验证（分支 `feat/personnel-pool-refactor`）：后端改动文件经测试门禁定向运行 109 项通过；Ruff、`python manage.py check`、迁移漂移检查通过，无新迁移；契约重新导出并生成客户端。前端 ESLint、TypeScript、`pnpm build:web` 通过。人员调配、待办与 `src/app` 目录 Vitest 共 25 个文件 302 项，首次运行 2 项失败：一项是新增归还用例未等待弹窗完成显示，补上等待后该文件 19 项通过；另一项是 `App.test.tsx` 在 25 个文件并发时超过 15 秒，单独重跑 35 项通过。`preview` 相关 11 个文件 90 项通过。
- 未验证：ChatGPT 内置浏览器实际验收、定向 Playwright 主流程、指定提交的完整远端 CI。本机 Django 实际连接的数据库与 AGENTS.md 所写基线不一致，见开发进度记录。

## 2026-11-29 申请记录与待办入口

业务口径见[领域文档 2026-11-29 用户确认](../domain/personnel-scheduling.md#2026-11-29-用户确认)。

- 接口：`GET /api/v1/annotation-projects/scheduling/rows` 新增可选查询参数 `todo`，取值为 `confirm` 或 `return`，仅适用于 `view=requests`；其他视图传入时返回 422。筛选和“待我处理在前”的排序都在搜索与分页之前执行，作用于完整结果集。不传 `todo` 的调用方只会看到排序变化，返回字段不变。
- 页面：在项人员页签改名为“申请记录”，卡片右上角新增“全部记录 / 待我确认 / 待归还”切换，“重置筛选”不清除该切换。待办中心的计数按钮带上 `todo` 参数；旧链接 `?view=requests` 继续打开全部记录。
- 本地验证（分支 `feat/personnel-requests-todo-entry`）：后端 `test_scheduling_workspace.py` 全部 39 项通过，其中新增 2 项分别覆盖原 PM 待确认、借入方待归还与计数一致。Ruff、`python manage.py check`、迁移漂移检查通过，无新迁移；契约已重新导出并生成客户端。前端 ESLint 与 TypeScript 通过；人员调配目录及 `SchedulingTodoLinks`、`TodoPage`、`TodoWorkspace` 共 9 个文件 77 项 Vitest 通过。
- 未验证：内置浏览器实际验收、定向 Playwright、`pnpm build:web`，以及指定提交的完整远端 CI。

## 放行记录

维护负责人应将上表未通过项附在发布单，区分已批准延期、缺验收证据和真实依赖。补验时登记数据截点、运行版本、办理角色、原业务 ID、预期与观察结果。真实工时、薪资、身份等敏感记录放在相应权限域。生产放行还需取得旧数据/未完成业务清单与复核签认、真实 SSO 与飞书收件回执、源版本与核算对账、迁移及回退演练、目标提交的完整 CI。当前未执行生产迁移或部署。
