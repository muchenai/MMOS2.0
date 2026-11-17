import type { Schema } from "./api";

export const customerContactRoles = [
  { name: "customer_poc_ids", role: "customer_poc", label: "客户POC" },
  { name: "customer_pm_ids", role: "customer_pm", label: "客户PM" },
  { name: "resource_bp_ids", role: "resource_bp", label: "资源BP" },
] as const;
export const customerTypeLabel = (value: unknown) =>
  value === "DIRECT" ? "直签" : value === "RESELL" ? "转手" : "未填写";
export function companyLabel(value: unknown): string {
  if (!value || typeof value !== "object") return "未确定公司主体";
  const company = value as Record<string, unknown>;
  return [company.short_name, company.full_name].filter(item => typeof item === "string" && item).join(" · ") || "未确定公司主体";
}
export function contactNames(value: unknown): string {
  if (!Array.isArray(value)) return "未填写";
  return (
    value
      .flatMap((person: unknown) =>
        person &&
        typeof person === "object" &&
        "name" in person &&
        typeof person.name === "string"
          ? [person.name]
          : [],
      )
      .join("、") || "未填写"
  );
}
export function customerContactValues(
  snapshot: Record<string, unknown>,
): Pick<
  Schema["ProjectCustomerUpdate"],
  "customer_type" | "customer_poc_ids" | "customer_pm_ids" | "resource_bp_ids"
> {
  return {
    customer_type:
      snapshot.customer_type === "DIRECT" || snapshot.customer_type === "RESELL"
        ? snapshot.customer_type
        : null,
    ...Object.fromEntries(
      customerContactRoles.map(({ name }) => [
        name,
        Array.isArray(snapshot[name]) ? snapshot[name] : [],
      ]),
    ),
  };
}
