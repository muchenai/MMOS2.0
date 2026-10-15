export function normalizePath(path: string): string {
  if (path === "/login") return "/";
  const normalized = path.replace(/\/$/, "") || "/";
  return normalized === "/customers" ? "/finance/customers" : normalized;
}

export function activeNavigationKey(path: string): string {
  if (/^\/attendance(?:\/|$)/.test(path)) return '/attendance';
  for (const prefix of ['/people', '/hr-approvals', '/personnel-changes']) if (path.startsWith(`${prefix}/`)) return prefix;
  if (/^\/projects(?:\/|$)/.test(path)) return "/projects";
  if (/^\/requirements(?:\/|$)/.test(path)) return "/requirements";
  if (/^\/applications(?:\/|$)/.test(path)) return "/applications";
  if (/^\/trials(?:\/|$)/.test(path)) return "/trials";
  if (/^\/outputs(?:\/|$)/.test(path)) return "/outputs";
  if (/^\/quotations(?:\/|$)/.test(path)) return "/quotations";
  return path;
}
