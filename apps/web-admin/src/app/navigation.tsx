import { canViewSettlements } from "../features/part-time-settlements/access";
import { projectPaymentPath } from "../features/part-time-settlements/paths";
import { financeAllowed } from "../shared/finance/fieldAccess";
import type { NavigationItem } from "@mmos/ui";
import { ApartmentOutlined, AuditOutlined, BankOutlined, CalendarOutlined, CheckSquareOutlined, FileDoneOutlined, FileTextOutlined, FolderOpenOutlined, HomeOutlined, SafetyOutlined, SettingOutlined, SyncOutlined, TeamOutlined, UserOutlined, WalletOutlined } from "@ant-design/icons";
import type { Capabilities } from "../features/projects/api";
import { canViewCustomerSummary, canViewRequirements, hasBusinessAccess } from "../features/projects/permissions";
import { activeNavigationKey } from "./router";
import { canOpenRenewalManagement, canReadApprovals } from '../features/hr/permissions';
import { outputAttendanceAccess } from "../features/output-attendance/access";
import { canGroupFinanceApprovals, canViewFinanceApprovals } from "../features/finance-approvals/access";
import { financeApprovalSections, financeApprovalSectionPath } from "../features/finance-approvals/presentation";
import { HR_APPROVAL_ROOT, type ApprovalDefinition } from '../features/hr/approvalSections';
import { canViewOutputPersonTypes } from '../features/output-person-types/access';
import { canOpenIncentiveSettings } from '../features/project-incentives/access';

export interface NavigationContext {
  capabilities: Capabilities;
  canReadAudit: boolean;
  approvalDefinitions?: readonly ApprovalDefinition[] | null;
}

export function buildNavigation({
  capabilities,
  canReadAudit,
  approvalDefinitions,
}: NavigationContext): NavigationItem[] {
  const projectItems: NavigationItem[] = [];
  const financeItems: NavigationItem[] = [];
  const hrItems: NavigationItem[] = [];
  const organizationItems: NavigationItem[] = [];
  const systemItems: NavigationItem[] = [
    { key: "/account", label: "我的账号" },
  ];

  const finance = financeAllowed(capabilities);
  const can = (code: string) => hasBusinessAccess(capabilities, code);
  if (finance && capabilities.operations?.['annotation.view_bank_accounts'] === true) financeItems.push({ key: '/finance/banking', label: '银行管理' });
  const customerItem: NavigationItem | undefined = finance && (can("annotation.view_customers") || can("annotation.create_customer"))
    ? { key: "/finance/customers", label: "客户管理" }
    : canViewCustomerSummary(capabilities) ? { key: "/finance/customers", label: "客户台账" } : undefined;
  if (finance && capabilities.operations?.["annotation.view_cash_journal"] === true) {
    financeItems.push({ key: "/workbench/cash", label: "日记账" });
  }
  if (canViewRequirements(capabilities)) {
    projectItems.push({ key: "/requirements", label: "需求列表" });
  }
  if (can("annotation.view_project")) {
    projectItems.push({ key: "/projects", label: "项目主库" });
    if (finance && can("annotation.view_settlement_invoice")) financeItems.push({ key: "/invoices", label: "开票台账" });
    if (finance && (can("annotation.view_settlement_receipt") || can("annotation.view_settlement_receivable"))) financeItems.push({ key: "/receipts", label: "收款台账" });
  }
  const outputAttendance = outputAttendanceAccess(capabilities);
  const canReadPersonnelSchedule = can("annotation.read_personnel_schedule");
  const management = [
    ...(can("annotation.view_application") ? [{ key: "/applications", label: "立项申请" }] : []),
    ...(can("annotation.view_trial") ? [{ key: "/trials", label: "试标管理" }] : []),
    ...((capabilities.permissions_mode === "LEGACY" ? can("annotation.view_project") : can("annotation.view_quotation")) ? [{ key: "/quotations", label: "报价管理" }] : []),
    ...(outputAttendance.output || outputAttendance.attendance ? [{ key: "/output-attendance", label: "产出出勤" }] : []),
    ...((capabilities.operations?.["annotation.manage_billing_applications"] === true || (can("annotation.view_project") && (can("annotation.view_acceptance") || can("annotation.create_acceptance")))) ? [{ key: "/acceptances", label: "验收管理" }] : []),
  ];
  if (canReadPersonnelSchedule) management.push({ key: "/project-people", label: "在项人员" });
  if (management.length) projectItems.push({
      key: "project-management",
      label: "项目管理",
      children: management,
    });
  if (canReadPersonnelSchedule) projectItems.push({ key: "/project-intern-pool", label: "待分配人员" });
  if (canViewOutputPersonTypes(capabilities) || canOpenIncentiveSettings(capabilities) || ['integration.configure_project_groups', 'approval.configure_project_approval'].some(code => capabilities.operations?.[code] === true)) {
    projectItems.push({ key: '/project-group-settings', label: '项目配置' });
  }

  if (finance && Object.values(capabilities.contracts ?? {}).some(Boolean)) financeItems.push({ key: '/contracts', label: '合同管理' });
  const generalApprovals = canViewFinanceApprovals(capabilities);
  const paymentAccess = canViewSettlements(capabilities);
  if (generalApprovals && canGroupFinanceApprovals(capabilities)) {
    financeItems.push({ key: '/finance/approvals', label: '财务审批', children: financeApprovalSections.map(section => ({ key: financeApprovalSectionPath(section.type), label: section.label })) });
  } else if (paymentAccess) {
    const children = [{ key: projectPaymentPath, label: '项目付款' }];
    if (generalApprovals) children.push({ key: '/finance/approvals', label: '审批记录' });
    financeItems.push({ key: generalApprovals ? 'finance-approval-categories' : '/finance/approvals', label: '财务审批', children });
  } else if (generalApprovals) {
    financeItems.push({ key: '/finance/approvals', label: '财务审批' });
  }
  if (can("hr.view_onboarding_candidates")) hrItems.push({ key: "/hr/candidates", label: "候选人库" });
  const personnelChanges: NavigationItem[] = [];
  if (can("hr.view_onboarding_cases")) personnelChanges.push({ key: "/hr/onboarding", label: "入职清单" });
  if (can("hr.issue_onboarding_material_links") || can("hr.review_onboarding_materials")) personnelChanges.push({ key: "/hr/onboarding-materials", label: "入职资料表" });
  if (canOpenRenewalManagement(capabilities)) personnelChanges.push({ key: "/hr/renewals", label: "续签管理" });
  if (personnelChanges.length) hrItems.push({ key: "hr-personnel-changes", label: "人事变动", children: personnelChanges });
  if (can("hr.view_onboarding_cases") || can("hr.view_employmentcontract")) hrItems.push({ key: "/hr/contracts", label: "人员合同管理" });
  if (can("hr.view_people")) hrItems.push({ key: "/people", label: "人员主库" });
  if (can("hr.view_people_dashboard")) hrItems.push({ key: "/hr/people-dashboard", label: "人事看板" });
  if (can("annotation.view_external_people") && can("annotation.view_project")) hrItems.push({ key: "/external-people", label: "外部人员库" });
  if (canReadApprovals(capabilities) && approvalDefinitions !== null) hrItems.push({
    key: HR_APPROVAL_ROOT,
    label: '人事审批',
    children: approvalDefinitions?.length ? approvalDefinitions.map(item => ({ key: item.route, label: item.name })) : undefined,
  });
  if (can("organization.view_departments") || can("organization.view_positions") || can("organization.view_work_locations")) organizationItems.push({ key: "/organization", label: "组织与职位维护" });
  if (can("organization.manage_operating_calendar")) organizationItems.push({ key: "/company-calendar", label: "公司工作日历" });
  if (finance && (capabilities.position_costs?.view_position_costs === true || capabilities.position_costs?.view_current_position_cost_summary === true)) financeItems.push({ key: '/position-costs', label: '岗位成本' });
  if (can('integration.view_sync') || can('integration.configure_hr_approvals')) hrItems.push({ key: "/directory-sync", label: "飞书同步中心" });

  if (capabilities.operations?.["iam.view_system_status"] === true) {
    systemItems.push({ key: "/system-status", label: "运行状态" });
  }
  if (canReadAudit) {
    systemItems.push({ key: "/audit", label: "安全审计" });
  }
  if (capabilities.view_permission_management) {
    systemItems.push({ key: "/permissions", label: "权限管理" });
  }

  return [
    { key: "/", label: "工作台" },
    ...(projectItems.length
      ? [{ key: "project-center", label: "项目中心", children: projectItems }]
      : []),
    ...(customerItem ? [customerItem] : []),
    ...((can("hr.view_recruitment_requests") || can("hr.submit_recruitment_request") || can("hr.review_recruitment_request")) ? [{ key: "recruitment", label: "招聘", children: [{ key: "/recruitment-requests", label: "招聘提报" }] }] : []),
    ...(hrItems.length
      ? [{ key: "hr-management", label: "人事管理", children: hrItems }]
      : []),
    ...(financeItems.length
      ? [{ key: "finance-management", label: "财务", children: financeItems }]
      : []),
    ...(organizationItems.length
      ? [{ key: "organization-management", label: "组织管理", children: organizationItems }]
      : []),
    { key: "system-management", label: "账号与系统", children: systemItems },
  ].map(withNavigationIcon);
}

const navigationIcons = {
  "/": HomeOutlined,
  "project-center": FolderOpenOutlined,
  "project-management": FolderOpenOutlined,
  "finance-management": WalletOutlined,
  "hr-management": TeamOutlined,
  "organization-management": ApartmentOutlined,
  "system-management": SettingOutlined,
  "/projects": FolderOpenOutlined,
  "/applications": FileDoneOutlined,
  "/trials": CheckSquareOutlined,
  "/quotations": FileTextOutlined,
  "/output-attendance": CalendarOutlined,
  "/acceptances": CheckSquareOutlined,
  "/project-group-settings": SettingOutlined,
  "/finance/customers": BankOutlined,
  "/finance/banking": BankOutlined,
  "/finance/approvals": AuditOutlined,
  "/workbench/cash": FileTextOutlined,
  "/hr/candidates": TeamOutlined,
  "/people": TeamOutlined,
  "/hr/people-dashboard": TeamOutlined,
  "/external-people": TeamOutlined,
  "/organization": ApartmentOutlined,
  "/position-costs": WalletOutlined,
  "/directory-sync": SyncOutlined,
  "/audit": AuditOutlined,
  "/permissions": SafetyOutlined,
  "/account": UserOutlined,
  "/system-status": SyncOutlined,
};

function withNavigationIcon(item: NavigationItem): NavigationItem {
  const Icon = navigationIcons[item.key as keyof typeof navigationIcons] ?? FileTextOutlined;
  return { ...item, icon: <Icon className="erp-navigation-icon" aria-hidden="true" />, ...(item.children ? { children: item.children.map(withNavigationIcon) } : {}) };
}

export function findNavigationLabel(
  items: NavigationItem[],
  path: string,
): string {
  if (path === "/settings") return "我的设置";
  const activeKey = activeNavigationKey(path);
  for (const item of items) {
    if (item.key === activeKey) return item.label;
    if (item.children) {
      const childLabel = findNavigationLabel(item.children, activeKey);
      if (childLabel) return childLabel;
    }
  }
  return activeKey === "/" ? "工作台" : "";
}
