export function monthQuery(key: string) { return new URLSearchParams(window.location.search).get(key) || ""; }
export function setMonthQuery(values: Record<string, string | number | undefined>) {
  const url = new URL(window.location.href);
  for (const [key, value] of Object.entries(values)) {
    if (value === undefined || value === "") url.searchParams.delete(key);
    else url.searchParams.set(key, String(value));
  }
  window.history.replaceState(window.history.state, "", url);
}
export function clearMonthDetailFilters() { setMonthQuery({search: undefined, target_type: undefined, target_id: undefined, page: undefined, history_page: undefined}); }
export function monthQueryId(key: string): number | undefined {
 const raw = monthQuery(key);
 const value = Number(raw);
 return /^[1-9]\d*$/.test(raw) && Number.isSafeInteger(value) ? value : undefined;
}
