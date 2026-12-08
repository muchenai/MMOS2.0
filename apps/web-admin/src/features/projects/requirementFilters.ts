import { requirementSections } from "./requirementSections";
import type { RequirementQuery } from "./api";

export type RequirementFilterStatus = "ALL" | NonNullable<RequirementQuery["status"]>;

export type RequirementFilterState = {
  customerId: number | undefined;
  search: string;
  page: number;
  status: RequirementFilterStatus;
};

export const REQUIREMENT_OWNED_PARAMS = ["customer_id", "search", "page", "status"] as const;

export const DEFAULT_REQUIREMENT_FILTERS: RequirementFilterState = {
  customerId: undefined,
  search: "",
  page: 1,
  status: "ALL",
};

const VALID_STATUSES: readonly string[] = [
  "DRAFT",
  "INCOMPLETE",
  "AVAILABLE",
  "CLAIMING",
  "CLAIMED",
  "OFFLINE",
];

function parsePositiveInt(raw: string | null): number | undefined {
  if (!raw) return undefined;
  return /^[1-9]\d*$/.test(raw) && Number.isSafeInteger(Number(raw)) ? Number(raw) : undefined;
}

export function readRequirementFiltersFromParams(query: URLSearchParams): RequirementFilterState {
  const status = query.get("status");
  return {
    customerId: parsePositiveInt(query.get("customer_id")),
    search: query.get("search") ?? "",
    page: Math.min(parsePositiveInt(query.get("page")) ?? 1, 100000),
    status: (VALID_STATUSES.includes(status ?? "") ? status : "ALL") as RequirementFilterStatus,
  };
}

export function normalizeRequirementFilters(
  raw: unknown,
  fallback: RequirementFilterState,
): RequirementFilterState {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return fallback;
  const obj = raw as Record<string, unknown>;
  const customerId =
    typeof obj.customerId === "number" && Number.isSafeInteger(obj.customerId) && obj.customerId > 0
      ? obj.customerId
      : undefined;
  const search = typeof obj.search === "string" ? obj.search : "";
  const page =
    typeof obj.page === "number" && Number.isSafeInteger(obj.page) && obj.page >= 1
      ? Math.min(obj.page, 100000)
      : 1;
  const status =
    typeof obj.status === "string" && VALID_STATUSES.includes(obj.status)
      ? (obj.status as RequirementFilterStatus)
      : "ALL";
  return { customerId, search, page, status };
}

export function writeRequirementFiltersToParams(
  path: string,
  filters: RequirementFilterState,
  query: URLSearchParams,
): void {
  if (filters.customerId) query.set("customer_id", String(filters.customerId));
  if (filters.search) query.set("search", filters.search);
  if (filters.page > 1) query.set("page", String(filters.page));
  if (path === "/requirements" && filters.status !== "ALL") query.set("status", filters.status);
}

export function readRequirementFilters(): RequirementFilterState {
  return readRequirementFiltersFromParams(new URLSearchParams(window.location.search));
}

export function requirementListUrl(path: string, filters: RequirementFilterState) {
  const query = new URLSearchParams();
  writeRequirementFiltersToParams(path, filters, query);
  return path + (query.size ? `?${query}` : "");
}

export function requirementDetailUrl(id: number, source: string) {
  if (source === "/requirements") return `/requirements/${id}`;
  return `/requirements/${id}?${new URLSearchParams({ return_to: source })}`;
}

export function requirementReturnTo() {
  const raw = new URLSearchParams(window.location.search).get("return_to");
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || /[\\\s]/.test(raw)) return "/requirements";
  const url = new URL(raw, window.location.origin);
  return url.origin === window.location.origin && requirementSections.some(section => section.path === url.pathname)
    ? url.pathname + url.search : "/requirements";
}
