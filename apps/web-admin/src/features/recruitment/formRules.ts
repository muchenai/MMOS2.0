export function exclusiveSelection(values?: string[]): string[] {
  if (!Array.isArray(values)) return [];
  if (!values.includes("不限")) return values;
  return values.at(-1) === "不限" ? ["不限"] : values.filter(value => value !== "不限");
}

export function validHttpUrl(value: string): boolean {
  try {
    return ["http:", "https:"].includes(new URL(value.trim()).protocol);
  } catch {
    return false;
  }
}

export function validateRecruitmentDates(earliest: string, deadline: string, today: string): string | undefined {
  if (deadline < today) return "截止入项时间不得早于今天";
  if (deadline < earliest) return "截止入项时间不得早于最早入项时间";
}
