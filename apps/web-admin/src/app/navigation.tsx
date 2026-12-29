import { canViewSettlements } from "../features/part-time-settlements/access";
import { projectPaymentPath } from "../features/part-time-settlements/paths";
import { financeAllowed } from "../shared/finance/fieldAccess";
import type { NavigationItem } from "@mmos/ui";
import { ApartmentOutlined, AuditOutlined, BankOutlined, CalendarOutlined, CheckSquareOutlined, DollarOutlined, FileDoneOutlined, FileTextOutlined, FolderOpenOutlined, GiftOutlined, HomeOutlined, SafetyOutlined, SettingOutlined, SyncOutlined, TeamOutlined, UserOutlined, WalletOutlined } from "@ant-design/icons";
import type { Capabilities } from "../features/projects/api";
import { canEnterTrials, canOpenCustomerManagement, canViewCustomerSummary, canViewRequirements, hasBusinessAccess } from "../features/projects/permissions";
import { activeNavigationKey } from "./router";
import { canAccessRecruitment } from "../features/recruitment/access";
import { canOpenRenewalManagement, canReadApprovals } from '../features/hr/permissions';
import { outputAttendanceAccess } from "../features/output-attendance/access";
import { canGroupFinanceApprovals, canViewFinanceApprovals } from "../features/finance-approvals/access";
import { financeApprovalSections, financeApprovalSectionPath } from "../features/finance-approvals/presentation";
import { HR_APPROVAL_ROOT, type ApprovalDefinition } from '../features/hr/approvalSections';
import { canViewOutputPersonTypes } from '../features/output-person-types/access';
import { canOpenIncentiveSettings } from '../features/project-incentives/access';
import {
  canViewAttendanceFusion,
  canViewCommissionLedgers,
  canOpenMonthlyTrial,
  canOpenPayslips,
  canViewMonthlyTrial,
  canViewPayrollEntities,
  canViewSalaryProfiles,
  canViewSocialSecurity,
  canViewSubsidyLedgers,
} from '../features/payroll/access';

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
  const fundItems: NavigationItem[] = [];
  const billingItems: NavigationItem[] = [];
  const hrItems: NavigationItem[] = [];
  const payrollItems: NavigationItem[] = [];
  const organizationItems: NavigationItem[] = [];
  const systemItems: NavigationItem[] = [
    { key: "/account", label: "我的账号" },
  ];

  const finance = financeAllowed(capabilities);
  const can = (code: string) => hasBusinessAccess(capabilities, code);
  const customerItem: NavigationItem | undefined = canOpenCustomerManagement(capabilities)
    ? { key: "/finance/customers", label: "客户管理" }
    : canViewCustomerSummary(capabilities) ? { key: "/finance/customers", label: "客户台账" } : undefined;
  if (finance && capabilities.operations?.["annotation.view_cash_journal"] === true) fundItems.push({ key: "/workbench/cash", label: "日记账" });
  if (finance && capabilities.operations?.['annotation.view_bank_accounts'] === true) fundItems.push({ key: '/finance/banking', label: '银行账户' });
  if (canViewRequirements(capabilities)) {
    projectItems.push({ key: "/requirements", label: "需求列表" });
  }
  if (can("annotation.view_project")) projectItems.push({ key: "/projects", label: "项目主库" });
  // 开票、回款按各自的结算权限显示，不再要求查看项目（2026-12-28 产品口径）。
  if (finance && can("annotation.view_settlement_invoice")) billingItems.push({ key: "/invoices", label: "开票" });
  if (finance && (can("annotation.view_settlement_receipt") || can("annotation.view_settlement_receivable"))) billingItems.push({ key: "/receipts", label: "回款" });
  const outputAttendance = outputAttendanceAccess(capabilities);
  const canReadPersonnelSchedule = can("annotation.read_personnel_schedule");
  const arrangesBilling = capabilities.operations?.["annotation.manage_billing_applications"] === true;
  const management = [
    ...(can("annotation.view_application") ? [{ key: "/applications", label: "立项申请" }] : []),
    ...(canEnterTrials(capabilities) ? [{ key: "/trials", label: "试标管理" }] : []),
    ...((capabilities.permissions_mode === "LEGACY" ? can("annotation.view_project") : can("annotation.view_quotation")) ? [{ key: "/quotations", label: "报价管理" }] : []),
    ...(outputAttendance.output || outputAttendance.attendance ? [{ key: "/output-attendance", label: "产出出勤" }] : []),
    ...((arrangesBilling || capabilities.can_initiate_member_acceptance || (can("annotation.view_project") && (can("annotation.view_acceptance") || can("annotation.create_acceptance")))) ? [{ key: "/acceptances", label: "验收管理" }] : []),
    ...(arrangesBilling ? [{ key: "/billing-applications", label: "开票安排" }] : []),
  ];
  if (canReadPersonnelSchedule || capabilities.can_view_projects) management.push({ key: "/project-people", label: "在项人员" });
  if (management.length) projectItems.push({
      key: "project-management",
      label: "项目管理",
      children: management,
    });
  if (canReadPersonnelSchedule) projectItems.push({ key: "/project-intern-pool", label: "可用人员" });
  if (canViewOutputPersonTypes(capabilities) || canOpenIncentiveSettings(capabilities) || ['integration.configure_project_groups', 'approval.configure_project_approval', 'hr.configure_project_training'].some(code => capabilities.operations?.[code] === true)) {
    projectItems.push({ key: '/project-group-settings', label: '项目配置' });
  }

  // Finance menu: funds, billing and collection, approvals and payments, then standalone pages.
  // The finance home is the workbench's 财务首页 tab, so it has no menu item of its own.
  if (fundItems.length) financeItems.push({ key: "finance-funds", label: "资金", children: fundItems });
  if (billingItems.length) financeItems.push({ key: "finance-billing", label: "开票与回款", children: billingItems });
  const generalApprovals = canViewFinanceApprovals(capabilities);
  const paymentAccess = canViewSettlements(capabilities);
  const groupedApprovals = generalApprovals && canGroupFinanceApprovals(capabilities);
  // Approval categories when the type is readable; otherwise project payment and/or the plain record list.
  const approvalItems: NavigationItem[] = groupedApprovals
    ? financeApprovalSections.map(section => ({ key: financeApprovalSectionPath(section.type), label: section.label }))
    : [...(paymentAccess ? [{ key: projectPaymentPath, label: '项目付款' }] : []), ...(generalApprovals ? [{ key: '/finance/approvals', label: '审批记录' }] : [])];
  if (generalApprovals && !groupedApprovals && !paymentAccess) financeItems.push({ key: '/finance/approvals', label: '审批与付款' });
  else if (approvalItems.length) financeItems.push({ key: groupedApprovals || !generalApprovals ? '/finance/approvals' : 'finance-approval-categories', label: '审批与付款', children: approvalItems });
  if (finance && Object.values(capabilities.contracts ?? {}).some(Boolean)) financeItems.push({ key: '/contracts', label: '公司合同' });
  if (finance && (capabilities.position_costs?.view_position_costs === true || capabilities.position_costs?.view_current_position_cost_summary === true)) financeItems.push({ key: '/position-costs', label: '岗位成本' });
  if (can("hr.view_onboarding_candidates")) hrItems.push({ key: "/hr/candidates", label: "候选人库" });
  const personnelChanges: NavigationItem[] = [];
  if (can("hr.view_onboarding_cases")) personnelChanges.push({ key: "/hr/onboarding", label: "入职清单" });
  if (can("hr.issue_onboarding_material_links") || can("hr.review_onboarding_materials")) personnelChanges.push({ key: "/hr/onboarding-materials", label: "入职资料表" });
  if (canOpenRenewalManagement(capabilities)) personnelChanges.push({ key: "/hr/renewals", label: "续签管理" });
  if (personnelChanges.length) hrItems.push({ key: "hr-personnel-changes", label: "人事变动", children: personnelChanges });
  if (
    can("hr.view_onboarding_cases") ||
    can("hr.view_employmentcontract") ||
    can("hr.view_contract_templates") ||
    can("hr.dispatch_contracts") ||
    can("hr.view_certificate_templates") ||
    can("hr.issue_certificates") ||
    can("hr.manage_school_documents")
  ) {
    hrItems.push({ key: "/hr/contracts", label: "人员合同管理" });
  }
  if (can("hr.view_people")) hrItems.push({ key: "/people", label: "人员主库" });
  if (can("annotation.view_external_people") && can("annotation.view_project")) hrItems.push({ key: "/external-people", label: "外部人员库" });
  if (canReadApprovals(capabilities) && approvalDefinitions !== null) hrItems.push({
    key: HR_APPROVAL_ROOT,
    label: '人事审批',
    children: approvalDefinitions?.length ? approvalDefinitions.map(item => ({ key: item.route, label: item.name })) : undefined,
  });
  if (canViewPayrollEntities(capabilities)) payrollItems.push({ key: '/payroll/entities', label: '公司发薪主体' });
  if (canViewSalaryProfiles(capabilities)) payrollItems.push({ key: '/payroll/profiles', label: '个人薪资档案' });
  if (canOpenMonthlyTrial(capabilities)) payrollItems.push({ key: '/payroll/monthly-trial', label: '月薪试算' });
  if (canViewMonthlyTrial(capabilities)) payrollItems.push({ key: '/payroll/closing', label: '月薪核对归档' });
  if (can('payroll.view_funding_estimates') || can('payroll.export_salary_approval_attachment')) payrollItems.push({ key: '/payroll/funding', label: '发薪备资预估' });
  if (can('payroll.view_profit_commissions')) payrollItems.push({ key: '/payroll/profit-commissions', label: '项目利润提成' });
  if (can('payroll.view_housing_fund') || can('payroll.view_intern_liability')) payrollItems.push({ key: '/payroll/coverage', label: '公积金与责任险' });
  if (canOpenPayslips(capabilities)) payrollItems.push({ key: '/payroll/payslips', label: '每月工资条' });
  if (canViewSubsidyLedgers(capabilities)) payrollItems.push({ key: '/payroll/subsidies', label: '补贴与稳岗' });
  if (canViewAttendanceFusion(capabilities)) payrollItems.push({ key: '/payroll/attendance-fusion', label: '月度考勤核对' });
  if (canViewSocialSecurity(capabilities)) payrollItems.push({ key: '/payroll/social-security', label: '社保五险管理' });
  if (canViewCommissionLedgers(capabilities)) payrollItems.push({ key: '/payroll/commissions', label: '提成与保底' });
  if (can("organization.view_companies") || can("organization.view_departments") || can("organization.view_positions") || can("organization.view_work_locations")) organizationItems.push({ key: "/organization", label: "组织与职位维护" });
  if (can("organization.manage_operating_calendar")) organizationItems.push({ key: "/company-calendar", label: "公司工作日历" });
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
    ...(canAccessRecruitment(capabilities) ? [{ key: "recruitment", label: "招聘", children: [{ key: "/recruitment-requests", label: "招聘提报" }] }] : []),
    ...(hrItems.length
      ? [{ key: "hr-management", label: "人事管理", children: hrItems }]
      : []),
    ...(payrollItems.length
      ? [{ key: "payroll-management", label: "薪资管理", children: payrollItems }]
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
  "payroll-management": WalletOutlined,
  "organization-management": ApartmentOutlined,
  "system-management": SettingOutlined,
  "/payroll/entities": BankOutlined,
  "/payroll/profiles": WalletOutlined,
  "/payroll/monthly-trial": WalletOutlined,
  "/payroll/subsidies": GiftOutlined,
  "/payroll/attendance-fusion": CalendarOutlined,
  "/payroll/social-security": SafetyOutlined,
  "/payroll/commissions": DollarOutlined,
  "/payroll/profit-commissions": DollarOutlined,
  "/projects": FolderOpenOutlined,
  "/applications": FileDoneOutlined,
  "/trials": CheckSquareOutlined,
  "/quotations": FileTextOutlined,
  "/output-attendance": CalendarOutlined,
  "/acceptances": CheckSquareOutlined,
  "/billing-applications": FileDoneOutlined,
  "/project-group-settings": SettingOutlined,
  "finance-funds": BankOutlined,
  "finance-billing": FileDoneOutlined,
  "/finance/customers": BankOutlined,
  "/finance/banking": BankOutlined,
  "/finance/approvals": AuditOutlined,
  "/workbench/cash": FileTextOutlined,
  "/hr/candidates": TeamOutlined,
  "/people": TeamOutlined,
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
