# 全系统业务动作与权限目录矩阵

代码基线：aef895e04e0f0f347fbe833f69ba9ffc1cd1d8cf。共 607 个目录项、59 个资源分类。

本表逐项覆盖当前 PERMISSION_CATALOG，不代表全部 Django 内建权限，也不证明每个接口均已鉴权。integrated 是源码目录标记；是否部署、角色是否获授、字段是否可见仍需环境验收。动作只列当前定义，新增建议见招聘试点与主文档。

每项的原始范围、目录提示依赖、依赖函数、字段属性和候选引用见 catalog.json；两类依赖可能不同，均不替代领域代码。

| 业务资源 | 目录项数 | 当前动作（包含标记为历史/待接入的项目） | 目录声明支持范围的并集 |
|---|---:|---|---|
| 验收与开票申请 (acceptance) | 13 | 内部审核通过、登记客户通过、新建验收、编辑验收、安排和提交开票申请、重试验收财务交接、内部审核退回、登记客户退回、提交验收、查看验收、查看验收历史、作废验收、撤回验收 | all、self |
| 立项申请 (application) | 10 | 审核通过、PMO发起立项并指定PM、创建子项目申请、直接立项、编辑申请、强制撤回申请、审核退回、提交审核、查看申请、撤回本人申请 | all、assigned、self |
| 人事审批事件 (approval_event) | 1 | 查看人事审批事件 | all、department、department_tree、departments、people |
| 人员任职 (assignment) | 3 | 变更主任职、维护主任职（历史）、查看任职历史 | all、department、department_tree、departments、people、self |
| 人员月度出勤与责任范围 (attendance_month) | 3 | 维护出勤责任范围、核对跨 PM 疑似重复出勤、查看全量人员月度出勤汇总 | all |
| 安全审计 (audit_event) | 2 | 查看全部安全日志、查看本人安全日志 | all、self |
| 权限管理 (authorization) | 1 | 查看权限配置 | all |
| 银行与流水 (bank_accounts) | 11 | 撤销银行导入、确认账户期初、预览银行流水、维护银行账户、管理内部转账、维护银行机构、关联银行流水、入账银行流水、核对银行余额、查看银行账户、查看银行原件 | all |
| 资金期初与余额 (cash_balance) | 6 | 确认公司资金期初、更正资金流水、更正公司资金期初、核对公司资金余额、核对历史资金流水、查看公司总余额 | all |
| 日记账操作 (cash_journal) | 2 | 分配日记账业务关联、登记日记账流水 | all |
| 公司 (company) | 4 | 初始化公司、编辑公司资料、启停公司、查看公司 | all |
| 公司日历 (company_calendar) | 1 | 维护公司工作日历 | all |
| 客户公司历史核对 (company_history) | 1 | 人工核对历史客户公司主体归属 | all |
| 合同读取 (contract) | 1 | 查看合同 | all |
| 合同来源 (contract_source) | 2 | 配置合同来源、删除合同同步配置 | all |
| 合同同步 (contract_sync) | 3 | 重试合同同步、同步合同、查看合同同步 | all |
| 客户主档 (customer) | 6 | 新增客户、删除客户、编辑客户资料、管理客户、启停客户、查看客户完整资料 | all |
| 客户联系人 (customer_contact) | 2 | 维护客户联系人、查看全部客户联系人 | all |
| 客户拜访 (customer_visit) | 2 | 维护客户拜访、查看客户拜访 | all |
| 部门 (department) | 6 | 新增部门、删除部门、编辑部门资料、调整部门层级、启停部门、查看部门 | all、department、department_tree、departments |
| 账号开通 (directory_account) | 1 | 开通通讯录人员登录 | all、department、department_tree、departments、people |
| 外部人员 (external_people) | 5 | 维护外部产出人员、合并外部人员档案、拆分外部人员档案、核实外部人员身份、查看外部人员档案 | all、self |
| 财务审批归集 (finance_approval) | 2 | 读取财务审批、查看财务审批记录 | all |
| 财务字段 (finance_field) | 391 | 完整查看、脱敏查看、修改、原件访问；逐字段单列于 catalog.md | all、self |
| 财务模块入口 (finance_workspace) | 1 | 访问财务模块 | all |
| 人事审批自动生效 (hr_approval) | 1 | 配置人事审批自动生效 | all |
| 项目月度出勤 (monthly_attendance) | 3 | 审核逾期项目月度出勤、提交项目月度出勤、查看项目月度出勤 | all、self |
| 产值成本利润 (operating_amount) | 3 | 查看经营成本及明细、查看经营利润及利润率、查看经营产值 | all、self |
| 经营周报与历史经营权限 (operating_report) | 7 | PMO批注经营周报、维护财务日记账、维护经营计算来源与公司日历、填写经营周报、查看财务日记账、财务查看全部经营数据、查看经营周报 | all、self |
| 经营来源 (operating_source) | 2 | 维护外部人员费率、维护项目计费天数 | all |
| 组织维护历史权限 (organization) | 1 | 维护组织职位（历史） | all |
| 产出来源配置 (output_configuration) | 2 | 维护产出配置、查看产出配置 | all、self |
| 项目产出 (output_fact) | 1 | 查看项目产出 | all、self |
| 产出人员类型 (output_person_type) | 1 | 配置产出人员类型 | all |
| 产出同步与补采 (output_sync) | 3 | 直接补采项目产出、审核项目产出补采、同步项目产出 | all、self |
| 人员主库 (person) | 5 | 新增人员、编辑人员资料、维护人员（历史）、启停人员、查看人员 | all、department、department_tree、departments、people、self |
| 人员账号关联 (person_link) | 1 | 关联人员账号 | all |
| 岗位 (position) | 5 | 新增职位、删除岗位、编辑职位资料、启停职位、查看职位 | all |
| 岗位成本 (position_cost) | 7 | 修改职位成本、新增职位成本、删除职位成本、导入职位成本、重试职位成本重算、查看当月职位成本摘要、查看完整职位成本 | all |
| 项目与生命周期 (project) | 20 | 编辑本人项目（历史）、结项、维护基础资料、确认立项、管理全部项目与立项（历史）、暂停执行、改派 PM、退回执行、申请执行招聘、发起最终验收、恢复执行、重试执行招聘、开始执行、进入结算、更新执行计划、更新项目进展、查看项目、查看项目历史、查看项目通知、作废项目 | all、self |
| 项目审批配置 (project_approval) | 2 | 配置项目审批、转派项目审批 | all |
| 项目公司纠正 (project_company) | 1 | 补填及更正项目公司主体 | all |
| 项目客户关联 (project_customer) | 1 | 维护全部项目客户信息 | all |
| 项目飞书群 (project_groups) | 1 | 配置项目飞书群 | all |
| 项目激励方案 (project_incentive) | 3 | 关联项目专项激励方案、查看项目专项激励方案、查看专项激励敏感附件 | all、self |
| 激励方案同步 (project_incentive_sync) | 2 | 配置项目专项激励同步、重试项目专项激励同步 | all |
| 项目签单 (project_signing) | 2 | 维护项目签单、查看项目签单 | all、self |
| 报价 (quotation) | 10 | 调整报价历史金额、直接修改报价、报价免审提交、编辑提交报价、执行项目报价、申请修改报价、登记报价差额处理、审核报价、审核报价修改、查看报价 | all、self |
| 招聘提报 (recruitment_request) | 5 | 分配招聘HR、重试招聘回写、审批招聘提报、提交招聘提报、查看招聘提报 | all、self |
| 业务需求 (requirement) | 6 | 承接需求、新建需求、编辑需求、提交需求、查看全部需求、查看可承接需求 | all、self |
| 回款分配 (settlement_allocation) | 1 | 冲销回款分配 | all、self |
| 发票 (settlement_invoice) | 4 | 登记发票、登记和更正发票（历史）、冲销发票、查看发票台账 | all、self |
| 回款 (settlement_receipt) | 5 | 分配回款、登记回款、登记和分配回款（历史）、冲销回款、查看回款台账 | all、self |
| 应收 (settlement_receivable) | 1 | 查看应收台账 | all、self |
| 财务汇总 (settlement_summary) | 2 | 查看开票回款进度（历史）、查看财务汇总 | all、self |
| 通讯录同步 (sync) | 6 | 确认人员组织导入、确认飞书回写、维护飞书映射、生成同步预览、重试同步明细、查看同步批次 | all、department、department_tree、departments、people |
| 运行状态与对象诊断 (system_status) | 1 | 查看系统运行状态 | all |
| 试标与资源申请 (trial) | 8 | 提交失败复盘、更正试标结果、登记试标结果、申请人员推荐、申请人员招聘、申请人员借调、启动试标复盘、查看试标 | all、self |
| 工作地点 (work_location) | 4 | 新增工作地点、删除工作地点、编辑工作地点、查看工作地点 | all |

## 资源分类说明

范围并集只用于盘点，不能给每个动作配置该分类全部范围。例如招聘审批仅 all，而查看支持 self/all。请查对应权限条目。
self 在不同领域含义不同：招聘按申请账号；项目按领域负责人；出勤还按 PM/PA 和责任规则。不得跨模块复用所有者定义。
assigned 当前用于指定审批任务，并不表示“对接招聘 HR”。部门/岗位是角色匹配选择器，也不自动成为业务数据范围。
通知、待办、文件预览等横向能力没有统一的单一目录资源项；应继承其业务对象的读取/执行权限，具体边界见主文档。
薪资核算与业务 Assistant 不因有模块骨架而被列为已完成权限能力。
