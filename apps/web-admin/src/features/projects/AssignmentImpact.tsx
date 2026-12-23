import { Alert, Table } from "antd";
import type { Schema } from "./api";

const scopeNames: Record<Schema["AssignmentOperationImpact"]["effective_scope"], string> = {
  none: "无权限", self: "本人", all: "全部", all_except_self: "全部（本人除外）",
  restricted: "限定部门 / 人员范围",
};

const potentialScopeNames: Record<Schema["AssignmentPotentialPermission"]["scope"], string> = {
  self: "本人", all: "全部", department: "本部门", department_tree: "本部门及下级",
  departments: "指定部门", people: "指定人员",
};

const PERMISSION_CODE_LABELS: Record<string, string> = {
  "hr.view_people": "查看人员主库",
  "hr.create_person": "新建人员档案",
  "hr.edit_person": "编辑人员资料",
  "hr.set_person_status": "变更人员在离职状态",
  "hr.view_assignment_history": "查看任职变更记录",
  "hr.change_primary_assignment": "调整主要任职信息",
  "hr.import_assignment_history": "补录历史任职记录",
  "hr.view_person_sensitive_profile": "查看人员敏感证件资料",
  "hr.view_person_bank_details": "查看人员银行卡明细",
  "hr.view_person_material_attachments": "查看人员资料附件",
  "hr.view_person_salary": "查看人员薪资信息",
  "hr.view_employmentcontract": "查看劳动合同台账",
  "hr.change_employmentcontract": "办理合同与续签",
  "hr.dispatch_contracts": "批量发起与发送合同",
  "hr.view_contract_templates": "查看合同模板与规则",
  "hr.manage_contract_templates": "管理合同模板与规则",
  "hr.issue_certificates": "开具人事证明",
  "hr.manage_school_documents": "管理学校证明与三方协议",
  "hr.view_onboarding_cases": "查看入职清单",
  "hr.change_pendingonboarding": "办理入职流程",
  "hr.view_onboarding_candidates": "查看候选人库",
  "hr.view_formal_candidate_register": "查看候选人详情",
  "hr.assess_onboarding_candidates": "评定候选人培训结果",
  "hr.view_people_dashboard": "查看人事数据看板",
  "hr.view_training_subsidy_amount": "查看培训补贴金额",
  "hr.submit_recruitment_request": "提交招聘需求",
  "hr.review_recruitment_request": "审批招聘需求",
  "hr.assign_recruitment_hr": "分配对接招聘HR",
  "annotation.view_project": "查看项目信息",
  "annotation.edit_project": "编辑项目信息",
  "annotation.view_customers": "查看客户信息",
  "annotation.create_customer": "新建客户信息",
  "annotation.edit_customer": "编辑客户信息",
  "annotation.read_personnel_schedule": "查看项目人员排班",
  "organization.view_departments": "查看部门架构",
  "organization.view_positions": "查看岗位信息",
  "organization.view_work_locations": "查看工作地点",
  "integration.view_approval_events": "查看飞书人事审批记录",
  "integration.configure_hr_approvals": "配置人事审批自动生效",
  "integration.view_sync": "查看飞书同步中心",
  "integration.preview_sync": "预检飞书通讯录同步",
  "integration.manage_mapping": "管理飞书组织映射",
  "payroll.view_payroll_entities": "查看公司发薪主体",
  "payroll.manage_payroll_entities": "维护公司发薪主体",
  "payroll.view_salary_profiles": "查看个人薪资档案",
  "payroll.manage_salary_profiles": "维护个人薪资档案",
  "payroll.change_payroll_bank_card": "变更员工发薪银行卡",
  "payroll.view_subsidy_ledgers": "查看补贴与稳岗台账",
  "payroll.manage_subsidy_ledgers": "维护补贴与稳岗台账",
  "payroll.view_attendance_fusion": "查看月度考勤核对",
  "payroll.manage_attendance_fusion": "维护月度考勤核对",
  "payroll.view_social_security": "查看社保五险台账",
  "payroll.manage_social_security": "维护社保五险台账",
  "payroll.view_commission_ledgers": "查看提成与保底台账",
  "payroll.manage_commission_ledgers": "维护提成与保底台账",
  "payroll.export_sensitive_payroll": "受控查看与导出薪资敏感明文",
  "audit.view_audit_logs": "查看操作审计日志",
};

const MODULE_PREFIX_LABELS: Record<string, string> = {
  hr: "人事管理",
  payroll: "薪资管理",
  annotation: "项目管理",
  organization: "组织架构",
  integration: "飞书同步",
  audit: "审计管理",
  iam: "账号权限",
};

function formatPermissionLabel(code: string): string {
  if (PERMISSION_CODE_LABELS[code]) return PERMISSION_CODE_LABELS[code];
  const [mod, action = ""] = code.split(".");
  const modLabel = MODULE_PREFIX_LABELS[mod] ?? "业务";
  if (action.startsWith("view_") || action.startsWith("read_")) return `${modLabel}查看权限`;
  if (action.startsWith("manage_") || action.startsWith("edit_") || action.startsWith("change_")) {
    return `${modLabel}维护权限`;
  }
  if (action.startsWith("create_")) return `${modLabel}新增权限`;
  if (action.startsWith("export_")) return `${modLabel}导出权限`;
  return `${modLabel}操作权限`;
}

export function AssignmentImpact({ impact }: { impact: Schema["CompanyAssignmentPreview"] }) {
  const before = new Map(impact.operations_before.map((row) => [row.permission_code, row.effective_scope]));
  const after = new Map(impact.operations_after.map((row) => [row.permission_code, row.effective_scope]));
  const codes = [...new Set([...before.keys(), ...after.keys()])].sort();
  return <>
    <Alert type="warning" showIcon title="确认任职变更影响" description={`登录条件${impact.login_ready ? "已满足" : "尚未满足"}；任职变更不会自动开通登录账号。修改表单后需要重新预览。`} />
    <Table size="small" pagination={false} rowKey="permission_code" scroll={{ x: 440 }}
      dataSource={codes.map((code) => ({
        permission_code: code,
        permission_label: formatPermissionLabel(code),
        before: scopeNames[before.get(code) ?? "none"],
        after: scopeNames[after.get(code) ?? "none"],
      }))}
      columns={[{ title: "权限", dataIndex: "permission_label" }, { title: "变更前范围", dataIndex: "before" }, { title: "变更后范围", dataIndex: "after" }]} />
    {!impact.login_ready && impact.potential_permissions.length > 0 && <Table size="small" pagination={false} rowKey="permission_code"
      dataSource={impact.potential_permissions} columns={[
        { title: "满足登录条件后可能生效的权限", dataIndex: "permission_code", render: (code: string) => formatPermissionLabel(code) },
        { title: "范围", dataIndex: "scope", render: (scope: Schema["AssignmentPotentialPermission"]["scope"]) => potentialScopeNames[scope] },
      ]} />}
  </>;
}
