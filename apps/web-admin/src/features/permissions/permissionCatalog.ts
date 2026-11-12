import type { State } from "./api";

export type CatalogPermission = State["catalog"][number];
export const permissionCategories = [
  { key: "projects", name: "项目管理" },
  { key: "acceptances", name: "分期验收" },
  { key: "customers", name: "客户管理" },
  { key: "operations", name: "经营与日记账" },
  { key: "contracts", name: "合同管理" },
  { key: "payroll", name: "职位成本" },
  { key: "finance", name: "开票与回款" },
  { key: "financeApprovals", name: "财务审批" },
  { key: "hr", name: "人事管理" },
  { key: "organization", name: "组织与职位" },
  { key: "iam", name: "账号与权限" },
  { key: "audit", name: "安全审计" },
  { key: "other", name: "其他权限" },
] as const;
type Category = typeof permissionCategories[number]["key"];
const descriptions: Record<string, { category: Category; description: string }> = {
  "annotation.manage_attendance_scope": { category: "hr", description: "独立维护 PM、项目或标准部门、PA 代提与有效月份；不会自动授予出勤读取、提报或审核。" },
  "annotation.view_attendance_month_summary": { category: "hr", description: "独立查看跨 PM 人员月度出勤汇总；还需全量出勤读取权限，合计仅使用当前有效出勤天数。" },
  "annotation.reconcile_attendance_duplicates": { category: "hr", description: "核对跨 PM 同项目同员工疑似重复并记录结论；不修改出勤业务值，仍需全量读取和汇总权限。" },
  'annotation.view_monthly_attendance': {category:'hr',description:'查看授权 PM 月表内项目/部门出勤、工资天数及金额和历史；读取、提报、HR 审核分别授权。'},
  'annotation.submit_monthly_attendance': {category:'hr',description:'提报授权 PM 及对象范围内当前月或上个月出勤；不自动取得历史读取或 HR 审核权限。'},
  'annotation.review_monthly_attendance': {category:'hr',description:'HR 审核固定出勤快照，只能通过或驳回；不授予项目出勤全量读取或修改权限。'},
  "annotation.view_project_output": { category: "projects", description: "查看授权项目的产出事实、人员历史和同步任务；不包含来源链接或文件配置。" },
  "annotation.sync_project_output": { category: "projects", description: "同步授权项目最近 15 个自然日的产出；历史日期需补采审核或独立直接补采权限。" },
  "annotation.review_project_output_backfill": { category: "projects", description: "审核授权项目的历史补采申请；只能通过或退回，项目与日期不能修改。" },
  "annotation.bypass_project_output_backfill": { category: "projects", description: "直接补采历史日期；仍须同步权限和对应项目数据范围。" },
  "annotation.view_project": { category: "projects", description: "查看授权范围内的项目；本人范围按项目 PM 判断，不自动取得编辑能力。" },
  "annotation.change_project": { category: "projects", description: "维护项目进展、管理文档和备注；基础资料维护还受全量管理资格限制，不包含改派 PM 或作废项目。" },
  "annotation.manage_all_projects": { category: "projects", description: "现有粗粒度管理权限，涉及全量项目、需求维护及立项管理等能力；授予前请核对实际职责和影响预览。" },
  "annotation.direct_create_project": { category: "projects", description: "直接立项；还须满足指定部门有效主任职、申请归属与状态等业务条件。" },
  "annotation.manage_customers": { category: "customers", description: "查询和维护客户资料，供需求与项目选择客户使用。" },
  "integration.view_finance_approval": { category: "financeApprovals", description: "独立查看四类财务审批的来源事实、附件引用和读取结果；不授予重新读取、审批或付款。" },
  "integration.read_finance_approval": { category: "financeApprovals", description: "重新读取已授权财务审批来源；仍需独立查看权限，不修改飞书审批结论，不产生实际付款或项目成本。" },
  "annotation.view_settlement": { category: "finance", description: "查看授权项目的开票及回款进度；不包含登记或更正。" },
  "annotation.manage_settlement": { category: "finance", description: "登记和更正发票；仍须满足项目可见性、业务状态和金额校验。" },
  "annotation.record_receipt": { category: "finance", description: "登记回款并分配至发票；仍须满足业务范围、金额及重复登记校验。" },
  "annotation.view_settlement_summary": { category: "finance", description: "查看可见项目的财务汇总；不包含任何台账或凭证读取权限。" },
  "annotation.view_settlement_invoice": { category: "finance", description: "查看授权项目的发票台账及必要分配信息；不授予回款、应收或验收详情读取。" },
  "annotation.view_settlement_receipt": { category: "finance", description: "查看授权项目的回款与分配行；不授予发票、应收或整体财务汇总读取。" },
  "annotation.view_settlement_receivable": { category: "finance", description: "查看授权项目的应收与余额；不授予完整发票或回款读取。" },
  "annotation.create_settlement_invoice": { category: "finance", description: "登记发票；需项目及发票查看、合法批次、金额与到期日，候选仅含必要信息。" },
  "annotation.reverse_settlement_invoice": { category: "finance", description: "冲销发票；需项目及发票查看，且无有效核销款，须填写原因和凭证。" },
  "annotation.create_settlement_receipt": { category: "finance", description: "登记未分配回款；需项目及回款查看。包含分配行时还需独立分配权限。" },
  "annotation.allocate_settlement_receipt": { category: "finance", description: "将回款分配至同项目应收；需项目及回款查看，不增加应收台账读取。" },
  "annotation.reverse_settlement_receipt": { category: "finance", description: "冲销无有效分配的整笔回款；需项目及回款查看，不授予分配冲销。" },
  "annotation.reverse_settlement_allocation": { category: "finance", description: "冲销一条有效回款分配；需项目及所属回款查看，不授予整笔回款冲销。" },
  "annotation.establish_project": { category: "projects", description: "登记报价确认并立项；须核对报价内部审核和客户确认资料。" },
  "annotation.start_project_execution": { category: "projects", description: "将已立项项目开始执行；不要求项目资料编辑或财务查看。" },
  "annotation.request_final_acceptance": { category: "projects", description: "发起最终验收；须完成全部交付范围及最终批次提交。" },
  "annotation.reopen_project_execution": { category: "projects", description: "将最终验收中的项目退回执行；原因必填，验收退回仍保留原自动联动。" },
  "annotation.start_project_settlement": { category: "projects", description: "推进至结算；全部有效验收及最终验收须客户通过。" },
  "annotation.close_project": { category: "projects", description: "确认结项；服务器核对验收、开票、应收、预收款与归档资料，不要求额外财务查看。" },
  "hr.manage_people": { category: "hr", description: "人员基础资料维护配置，不包含工资、薪资明细或完整简历权限。" },
  "hr.manage_assignment": { category: "hr", description: "主任职维护配置，涉及部门、职位、主管及任职历史；不等于人员离职处理。" },
  "organization.manage_structure": { category: "organization", description: "部门与职位结构维护配置；组织层级和启停仍受业务约束。" },
  "iam.manage_person_links": { category: "iam", description: "内部人员与登录账号的关联配置；授权本身不会创建登录身份。" },
  "iam.view_permission_management": { category: "iam", description: "查看权限配置与授权来源，不授予发布权限；当前配置发布仍限有效超级管理员。" },
  "audit.view_auditevent": { category: "audit", description: "安全日志查看配置；具体可见范围以业务实际接入及授权校验为准。" },
  "audit.view_all_audit_events": { category: "audit", description: "全量安全日志查看配置，可能包含其他人员的安全操作记录。" },
};

export function permissionInfo(permission: CatalogPermission) {
  if (permission.finance_resource || permission.code === "iam.access_finance") return { category: "finance" as const, description: "财务模块与逐字段授权。页面、动作、范围及依赖分别校验，配置不自动补授前置权限。" };
  const moduleCategory: Record<string, Category> = { annotation: "projects", hr: "hr", organization: "organization", iam: "iam", audit: "audit" };
  if (permission.module === "annotation" && permission.object === "acceptance") return {
    category: "acceptances" as const,
    description: permission.action === "view_history" ? "独立查看验收修订历史；还需项目及验收查看。" : permission.action === "create" ? "新建执行中项目的验收批次；需项目查看，无验收查看时仅返回本次新建结果。" : permission.action === "view" ? "查看可见项目范围内的验收批次；修订历史另需独立授权。" : "此动作独立授权；还需项目及验收查看，并满足批次状态、版本与材料等业务条件。",
  };
  const objectCategory: Record<string, Category> = {
    bank: 'finance', bank_account: 'finance', bank_import: 'finance', bank_transfer: 'finance',
    customer: "customers", external_people: "hr", operating_report: "operations",
    operating_source: "operations", operating_amount: "operations", cash_journal: "operations",
    contract: "contracts", contract_source: "contracts", contract_sync: "contracts", position_cost: "payroll",
  };
  return descriptions[permission.code] ?? {
    category: objectCategory[permission.object] ?? moduleCategory[permission.module] ?? "other",
    description: "已由后端注册；可用范围与接入状态以下方目录信息为准。",
  };
}

export function integrationLabel(status: string) {
  return status === "integrated" ? "已接入" : status === "pending" ? "拟生效配置" : "接入状态待确认";
}
