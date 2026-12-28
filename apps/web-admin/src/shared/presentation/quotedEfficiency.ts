/** 报价人效（REQ-0039）：每人每小时的标准产量，精度与单价一致，仅计件报价使用。 */
export const QUOTED_EFFICIENCY_LABEL = "报价人效";
export const QUOTED_EFFICIENCY_UNIT = "件/人/小时";
export const QUOTED_EFFICIENCY_PLACEHOLDER = "选填，请填写每人每小时的标准产量。";
export const QUOTED_EFFICIENCY_ERROR = "请输入大于 0 的数字，或留空。无需填写单位。";
export const PIECEWORK = "计件";

/** Canonical display text without trailing zeros ("15.500000" -> "15.5"); null when empty. */
export function formatQuotedEfficiency(value: string | number | null | undefined): string | null {
  if (value == null || value === "") return null;
  const text = String(value).trim();
  if (!/^\d+(?:\.\d+)?$/.test(text)) return text;
  const [whole, fraction = ""] = text.split(".");
  const kept = fraction.replace(/0+$/, "");
  return kept ? `${whole}.${kept}` : whole;
}

/** Read-only text with the fixed unit; an empty value is shown as 未填写, never as 0. */
export function quotedEfficiencyText(value: string | number | null | undefined): string {
  const formatted = formatQuotedEfficiency(value);
  return formatted == null ? "未填写" : `${formatted} ${QUOTED_EFFICIENCY_UNIT}`;
}

/** Same bounds as 单价 (12 integer and 6 decimal digits), but strictly positive; empty is valid. */
export function isValidQuotedEfficiency(value: unknown): boolean {
  if (value == null || value === "") return true;
  const text = String(value).trim();
  return /^(?:0|[1-9]\d{0,11})(?:\.\d{1,6})?$/.test(text) && /[1-9]/.test(text);
}

/** Request value: trimmed decimal string, or null to clear. */
export function quotedEfficiencyInput(value: unknown): string | null {
  if (value == null) return null;
  const text = String(value).trim();
  return text ? text : null;
}

/** Compares by value so "12.5" and the stored "12.500000" are not treated as a change. */
export function sameQuotedEfficiency(left: unknown, right: unknown): boolean {
  const canonical = (value: unknown) => formatQuotedEfficiency(quotedEfficiencyInput(value));
  return canonical(left) === canonical(right);
}
