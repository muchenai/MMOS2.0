export function validAttendanceMonth(value: string | null | undefined) {
  return value && /^\d{4}-(0[1-9]|1[0-2])$/.test(value) && !value.startsWith("0000") ? value : undefined;
}

export function isRetiredAttendancePath(path: string) {
  return /^\/attendance\/(projects|submissions|batches)(?:\/|$)/.test(path);
}

export function attendanceBookmarkDestination(path: string, search: string, hash: string) {
  const params = new URLSearchParams(search);
  const projectMonth = /^\/attendance\/projects(?:\/\d+)?\/month\/([^/]+)\/?$/.exec(path)?.[1];
  const month = validAttendanceMonth(projectMonth) ?? validAttendanceMonth(params.get("month"));
  if (month) params.set("month", month);
  else params.delete("month");
  const query = params.toString();
  return `/attendance${query ? `?${query}` : ""}${hash}`;
}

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
