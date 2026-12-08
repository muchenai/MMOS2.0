const lists = /^\/(?:todos|acceptances|billing-applications|invoices|receipts|finance\/customers|finance\/part-time-settlements|finance\/approvals(?:\/(?:project-payment|expense-claim|corporate-payment|loan-request))?|projects\/[1-9]\d*(?:\/finance)?)$/;

function localUrl(value: string): URL | undefined {
  if (!value.startsWith("/") || value.startsWith("//") || value.length > 4096 || Array.from(value).some(char => char.charCodeAt(0) <= 32 || char.charCodeAt(0) === 127 || char.charCodeAt(0) === 92)) return undefined;
  try {
    const url = new URL(value, window.location.origin);
    return url.origin === window.location.origin ? url : undefined;
  } catch { return undefined; }
}
export function withFinanceReturnTo(detailPath: string, source = window.location.pathname + window.location.search): string {
  const origin = localUrl(source);
  if (!origin || !lists.test(origin.pathname)) return detailPath;
  const detail = new URL(detailPath, window.location.origin);
  detail.searchParams.set("return_to", origin.pathname + origin.search + origin.hash);
  return detail.pathname + detail.search;
}
export function financeReturnTo(fallback: string, allowedPaths: readonly string[] = [fallback]): string {
  const raw = new URLSearchParams(window.location.search).get("return_to");
  const candidate = raw ? localUrl(raw) : undefined;
  const allowed = new Set([fallback, ...allowedPaths].map(path => localUrl(path)?.pathname));
  return candidate && lists.test(candidate.pathname) && allowed.has(candidate.pathname) ? candidate.pathname + candidate.search + candidate.hash : fallback;
}
export function financePage(key: string): number {
  const value = new URLSearchParams(window.location.search).get(key) || "1";
  return /^[1-9]\d{0,4}$/.test(value) ? Number(value) : 1;
}
export function financePageFromParams(params: URLSearchParams, key: string): number {
  const value = params.get(key) || "1";
  return /^[1-9]\d{0,4}$/.test(value) ? Number(value) : 1;
}
export function financeReturnPathname(): string | undefined {
  const raw = new URLSearchParams(window.location.search).get("return_to");
  return raw ? localUrl(raw)?.pathname : undefined;
}
export function updateFinanceQuery(values: Record<string, string | number | undefined>): void {
  const query = new URLSearchParams(window.location.search);
  for (const [key, value] of Object.entries(values)) {
    if (value == null || value === "") query.delete(key); else query.set(key, String(value));
  }
  const search = query.toString();
  const nextUrl = window.location.pathname + (search ? `?${search}` : "") + window.location.hash;
  const currentUrl = window.location.pathname + window.location.search + window.location.hash;
  if (nextUrl !== currentUrl) {
    window.history.replaceState(window.history.state, "", nextUrl);
  }
}
