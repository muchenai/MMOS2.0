export function normalizePath(path: string): string {
  if (path === "/login") return "/";
  return path.replace(/\/$/, "") || "/";
}

export function activeNavigationKey(path: string): string {
  if (/^\/projects(?:\/|$)/.test(path)) return "/projects";
  if (/^\/requirements(?:\/|$)/.test(path)) return "/requirements";
  if (/^\/applications(?:\/|$)/.test(path)) return "/applications";
  return path;
}
