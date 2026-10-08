export function personName(value: unknown): string {
  return typeof value === "string" && value.trim() ? value.trim() : "姓名未维护";
}
