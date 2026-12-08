import type { AccountPageStore } from "../../shared/navigation/pageStateStore";

export const ATTENDANCE_QUERY_KEYS = [
  "month",
  "owner",
  "view",
  "tab",
  "search",
  "target_type",
  "target_id",
  "page",
  "history_page",
] as const;

export type AttendanceQueryKey = (typeof ATTENDANCE_QUERY_KEYS)[number];
export type AttendanceMonthCache = Partial<Record<AttendanceQueryKey, string>>;

export const ATTENDANCE_CACHE_SLOT = "attendance.month";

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

export function parsePositiveMonthId(raw: string | undefined): number | undefined {
  if (!raw) return undefined;
  const value = Number(raw);
  return /^[1-9]\d*$/.test(raw) && Number.isSafeInteger(value) ? value : undefined;
}

export function monthQuery(key: string) { return new URLSearchParams(window.location.search).get(key) || ""; }

export function hasExplicitAttendanceUrl(): boolean {
  const params = new URLSearchParams(window.location.search);
  return ATTENDANCE_QUERY_KEYS.some((key) => params.has(key));
}

export function readAttendanceUrlSnapshot(): AttendanceMonthCache {
  const params = new URLSearchParams(window.location.search);
  const snapshot: AttendanceMonthCache = {};
  for (const key of ATTENDANCE_QUERY_KEYS) {
    const value = params.get(key);
    if (value) snapshot[key] = value;
  }
  return snapshot;
}

export function normalizeAttendanceMonthCache(
  raw: unknown,
  fallback: AttendanceMonthCache = {},
): AttendanceMonthCache {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return fallback;
  const obj = raw as Record<string, unknown>;
  const normalized: AttendanceMonthCache = {};
  for (const key of ATTENDANCE_QUERY_KEYS) {
    const value = obj[key];
    if (typeof value === "string" && value) normalized[key] = value;
  }
  return normalized;
}

export function syncAttendanceStoreFromUrl(store: AccountPageStore | null | undefined): void {
  if (!store) return;
  store.write<AttendanceMonthCache>(ATTENDANCE_CACHE_SLOT, readAttendanceUrlSnapshot());
}

export function resolveAttendanceSnapshot(store: AccountPageStore | null | undefined): {
  explicit: boolean;
  params: AttendanceMonthCache;
} {
  const explicit = hasExplicitAttendanceUrl();
  if (explicit) {
    return { explicit: true, params: readAttendanceUrlSnapshot() };
  }
  if (!store) {
    return { explicit: false, params: {} };
  }
  return {
    explicit: false,
    params: store.read<AttendanceMonthCache>(ATTENDANCE_CACHE_SLOT, {}, normalizeAttendanceMonthCache),
  };
}

export function setMonthQuery(
  values: Record<string, string | number | undefined>,
  store?: AccountPageStore | null,
) {
  const url = new URL(window.location.href);
  for (const [key, value] of Object.entries(values)) {
    if (value === undefined || value === "") url.searchParams.delete(key);
    else url.searchParams.set(key, String(value));
  }
  window.history.replaceState(window.history.state, "", url);
  syncAttendanceStoreFromUrl(store);
}

export function clearMonthDetailFilters(store?: AccountPageStore | null) {
  setMonthQuery(
    { search: undefined, target_type: undefined, target_id: undefined, page: undefined, history_page: undefined },
    store,
  );
}

export function monthQueryId(key: string): number | undefined {
  return parsePositiveMonthId(monthQuery(key));
}
