# 外部产出人员自动建档

用户已确认：产出只有姓名，系统读取时自动生成唯一编号并绑定项目；按已讨论方案实现。

## 规则
- 复用 annotation.ExternalWorkSubject，不向 hr.Person / IAM / ProjectMember 自动写入。
- 仅已接受的 DETAIL 产出按共享分类器明确为 external 且无 HR Person 时建档；预览、异常行、项目外、SUMMARY 不建档。
- 档案编号使用 EXT 前缀、系统唯一稳定值；来源姓名不作为全局自然人身份。姓名仅 trim，不做拼音/同义/模糊匹配。
- 来源自动归并限定项目与逻辑来源；仅有姓名时按明确外部类别与 trim 姓名建未核实来源身份。源表若已有明确外部编号，优先按类别与编号区分，不能把同名不同编号的人员合并。不同来源或项目默认不同档案。重复/并发任务不得重复建档。
- 复用外部主体，建立来源身份及产出关联。保留原 person_key、business_key、金额和计算口径，不重写历史计算，不增加产出事实。
- 新参与关系支持外部主体，仍独立于正式任职和考勤资格。缺行、换源不删除人员历史，不自动退出。
- 人员库位于人事管理，项目经理仅可见可访问项目的外部资料。核实、明确关联、拆分需独立管理权限且核对源/目标全部项目范围，版本锁和审计。不得自动授权任何账号。
- 同名拆分只针对明确选中的产出事实。后续同源记录不能自动判断同名自然人，必须保留核实边界，不能宣称已可靠识别。
- 已被正式 ProjectMember 引用的档案在新入口只读（包含关联目标），避免修改核实状态间接改变考勤资格；正式人员维护继续走既有入组流程。
- SHEETS 多行记录的数量变更会改变内容指纹。若需替换的旧事实带有人工拆分身份，停止本次同步并保留旧事实及身份，返回明确中文原因；不得猜测新旧人员对应关系。未变更的拆分记录不妨碍其他普通记录更新。
- 项目人员保留配置人员，产出成员含内部及外部，展示人员编号、姓名、性质、公司职位、项目岗位、工作类型、来源、首末参与日期；支持搜索和内外部筛选，保持原分页。
- 外部公司职位无依据显示 —，工作类型不当项目任命；状态显示未核实/已核实。
- 历史补齐先预览，再显式应用，仅已有有效事实；不自动执行真实回填。
- 集成最新主线时新增内部来源身份键；不改写历史 fact/person/business key。旧空键映射仅依据锁内发布前旧事实的唯一一致证据固定键，不改人员或数量；歧义拒绝，孤立档案不按姓名认领。明确编号未变时改名仍保留原来源身份和人工拆分。
- 本轮不合并、不推送、不部署、不迁移真实库。

## 接口协作约定
- 所有路由在 annotation 项目路由下，服务公开出口位于 annotation.services。
- ProjectPersonnelOut 增加 member_type INTERNAL/EXTERNAL、external_subject_id nullable、identity_status nullable；employee_no 外部填 subject_code（前端列名改人员编号）。
- 外部列表 GET external-people：search、project_id 可选、offset、limit，返回 count/items；items 包含 id, subject_code, display_name, identity_status, version, projects [{project_id,project_code,project_name}], first_work_date,last_work_date,can_manage。
- 详情 GET external-people/{subject_id}：上述字段 + sources [{id,project_id,project_code,project_name,logical_source_id,source_name,version}] + facts [{id,project_id,work_date,work_type,source_record_key}]（事实分页独立接口可由 API 任务确定，必须有限量）。
- 核实 POST external-people/{subject_id}/verify {version,reason}；关联 POST external-people/{subject_id}/link {version,target_subject_id,target_version,reason}；拆分 POST external-people/{subject_id}/split {version,fact_ids,reason,display_name}。版本冲突409、范围不足403、不猜姓名。默认整档案关联不得移动不可见项目资料。
- 历史补齐 POST projects/{project_id}/external-people/reconcile {apply:false, preview_token?:str}：counts created/linked/skipped；显式apply须签名token且检测事实变化，过期或变化拒绝。
- 管理权限 annotation.manage_external_people（all）；名单读取按项目读取范围，不开放全HR读取。外部库菜单按 annotation.view_project 能力可见。

## 部署与使用边界
- 部署前执行完整迁移图（外部档案 0094/0095、主线外部费率阶段 0094、合流 0096 及来源身份键 0097），然后同步更新后端、前端和产出 Worker。真实库升级仅在后续明确授权、备份及恢复演练后执行。
- 新权限仅注册，不自动授权。查看沿用项目读取权限，核实/关联/拆分需显式授予“维护外部产出人员”，并且全部相关项目均在当前可见范围内。
- 历史补齐通过项目人员的预览/确认入口，仍要求既有产出同步权限；预览有效期 15 分钟，期间事实变化须重新预览。补齐仅关联已有事实，不重新抓取表格、不重算金额。
- 没有稳定编号时，系统编号标识来源档案，不证明跨项目为同一自然人。不同来源/项目的同名资料默认隔离，明确人工核实后才允许关联。
- 源表人工拆分记录变动触发拦截时，不可绕过校验重置身份。管理员须先核实相关源行、旧事实及档案；无法确认时保留旧数据，优先改用有稳定行 ID 的来源。后续若需要跨替换重新定位某一拆分行，应另行设计显式确认流程。

## 验收
自动建档/幂等/跨来源同名隔离/同人多行/类型冲突/事务回滚/授权撤销/管理版本并发/来源改名/历史补齐无副作用；前端中文字段、筛选、只读权限及失败保留输入；原有产出、成本、人员归属回归。
