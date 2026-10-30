import { approvalSection } from '../features/hr/approvalSections';

export function normalizePath(path: string): string {
  if (path === "/login") return "/";
  const normalized = path.replace(/\/$/, "") || "/";
  return normalized === "/customers" ? "/finance/customers" : normalized;
}

export function activeNavigationKey(path: string): string {
  if (path === "/workbench/cash") return "/workbench/cash";
  if (/^\/workbench(?:\/|$)/.test(path)) return '/';
  const section = approvalSection(path);
  if (section) return section.path;
  if (/^\/(outputs|attendance|output-attendance)(?:\/|$)/.test(path)) return "/output-attendance";
  for (const prefix of ['/people', '/external-people', '/hr-approvals', '/personnel-changes']) if (path.startsWith(`${prefix}/`)) return prefix;
  if (/^\/(invoices|receipts)(?:\/|$)/.test(path)) return `/${path.split("/")[1]}`;
  if (/^\/finance-groups\//.test(path)) return "/invoices";
  if (/^\/projects(?:\/|$)/.test(path)) return "/projects";
  if (/^\/finance\/approvals(?:\/|$)/.test(path)) return "/finance/approvals";
  if (/^\/finance\/customers(?:\/|$)/.test(path)) return "/finance/customers";
  if (/^\/requirements(?:\/|$)/.test(path)) return "/requirements";
  if (/^\/applications(?:\/|$)/.test(path)) return "/applications";
  if (/^\/trials(?:\/|$)/.test(path)) return "/trials";
  if (/^\/quotations(?:\/|$)/.test(path)) return "/quotations";
  return path;
}
