export function normalizePath(path: string): string {
  if (path === "/login") return "/";
  return path.replace(/\/$/, "") || "/";
}

export function activeNavigationKey(path: string): string {
  if (/^\/projects\/\d+\/trial$/.test(path)) return "/trials";
  if (/^\/projects(?:\/|$)/.test(path)) return "/projects";
  if (path === "/trials" || path === "/todos") return path;
  if (/^\/requirements(?:\/|$)/.test(path)) return "/requirements";
  if (/^\/applications(?:\/|$)/.test(path)) return "/applications";
  return path;
}
