import { requirementSections } from "./requirementSections";
import type { RequirementQuery } from "./api";

export function readRequirementFilters() {
  const query = new URLSearchParams(window.location.search);
  const positive = (key: string) => {
    const raw = query.get(key) ?? "";
    return /^[1-9]\d*$/.test(raw) && Number.isSafeInteger(Number(raw)) ? Number(raw) : undefined;
  };
  const status = query.get("status");
  return {
    customerId: positive("customer_id"),
    search: query.get("search") ?? "",
    page: Math.min(positive("page") ?? 1, 100000),
    status: (["DRAFT", "INCOMPLETE", "AVAILABLE", "CLAIMING", "CLAIMED", "OFFLINE"].includes(status ?? "")
      ? status : "ALL") as "ALL" | NonNullable<RequirementQuery["status"]>,
  };
}

export function requirementListUrl(path: string, filters: ReturnType<typeof readRequirementFilters>) {
  const query = new URLSearchParams();
  if (filters.customerId) query.set("customer_id", String(filters.customerId));
  if (filters.search) query.set("search", filters.search);
  if (filters.page > 1) query.set("page", String(filters.page));
  if (path === "/requirements" && filters.status !== "ALL") query.set("status", filters.status);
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
