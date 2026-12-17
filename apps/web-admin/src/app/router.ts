import { canonicalApprovalPath, HR_APPROVAL_ROOT, isApprovalCategoryPath, LEGACY_ONBOARDING_APPROVAL } from '../features/hr/approvalSections';
import { legacyProjectPaymentPath, projectPaymentPath } from '../features/part-time-settlements/paths';
import { financeApprovalNavigationSection, financeApprovalSectionPath } from '../features/finance-approvals/presentation';

export function normalizePath(path: string): string {
  if (path === "/login") return "/";
  const normalized = path.replace(/\/$/, "") || "/";
  return normalized === "/customers" ? "/finance/customers" : canonicalApprovalPath(normalized);
}

export function activeNavigationKey(path: string, groupFinanceApprovals = true): string {
  if (/^\/project-(people|intern-pool)(?:\?|$)/.test(path)) return path.split('?')[0];
  if (legacyProjectPaymentPath(path)) return projectPaymentPath;
  if (/^\/cli(?:\/|$)/.test(path)) return '/account';
  const financeSection = financeApprovalNavigationSection(path);
  if (financeSection && groupFinanceApprovals) return financeApprovalSectionPath(financeSection.type);
  if (path === "/workbench/cash") return "/workbench/cash";
  if (/^\/workbench(?:\/|$)/.test(path)) return '/';
  const approvalPath = canonicalApprovalPath(path);
  if (isApprovalCategoryPath(approvalPath)) return approvalPath;
  if (path === HR_APPROVAL_ROOT) return HR_APPROVAL_ROOT;
  if (path === LEGACY_ONBOARDING_APPROVAL) return HR_APPROVAL_ROOT;
  if (/^\/(outputs|attendance|output-attendance)(?:\/|$)/.test(path)) return "/output-attendance";
  if (/^\/personnel-changes\/\d+$/.test(path)) return '/people';
  for (const prefix of ['/recruitment-requests', '/people', '/external-people', '/hr/onboarding', '/hr-approvals']) if (path.startsWith(`${prefix}/`)) return prefix;
  if (/^\/(invoices|receipts)(?:\/|$)/.test(path)) return `/${path.split("/")[1]}`;
  if (/^\/finance\/billing-applications\//.test(path)) return "/invoices";
  if (/^\/billing-applications\//.test(path)) return "/billing-applications";
  if (/^\/finance-groups\//.test(path)) return "/invoices";
  if (/^\/projects(?:\/|$)/.test(path)) return "/projects";
  if (/^\/finance\/approvals(?:\/|$)/.test(path)) return "/finance/approvals";
  if (/^\/finance\/customers(?:\/|$)/.test(path)) return "/finance/customers";
  if (/^\/finance\/banking(?:\/|$)/.test(path)) return "/finance/banking";
  if (/^\/payroll\/monthly-trial(?:\/|$)/.test(path)) return "/payroll/monthly-trial";
  if (/^\/payroll\/closing(?:\/|$)/.test(path)) return "/payroll/closing";
  if (/^\/payroll\/funding(?:\/|$)/.test(path)) return "/payroll/funding";
  if (/^\/payroll\/profit-commissions(?:\/|$)/.test(path)) return "/payroll/profit-commissions";
  if (/^\/payroll\/coverage(?:\/|$)/.test(path)) return "/payroll/coverage";
  if (/^\/payroll\/payslips(?:\/|$)/.test(path)) return "/payroll/payslips";
  if (/^\/payroll\/entities(?:\/|$)/.test(path)) return "/payroll/entities";
  if (/^\/payroll\/profiles(?:\/|$)/.test(path)) return "/payroll/profiles";
  if (/^\/payroll\/subsidies(?:\/|$)/.test(path)) return "/payroll/subsidies";
  if (/^\/payroll\/attendance-fusion(?:\/|$)/.test(path)) return "/payroll/attendance-fusion";
  if (/^\/payroll\/social-security(?:\/|$)/.test(path)) return "/payroll/social-security";
  if (/^\/payroll\/commissions(?:\/|$)/.test(path)) return "/payroll/commissions";
  if (/^\/requirements(?:\/|$)/.test(path)) return "/requirements";
  if (/^\/applications(?:\/|$)/.test(path)) return "/applications";
  if (/^\/trials(?:\/|$)/.test(path)) return "/trials";
  if (/^\/quotations(?:\/|$)/.test(path)) return "/quotations";
  return path;
}
