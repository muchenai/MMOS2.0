export function formatUnitPrice(value: string | number | null | undefined): string {
  if (value == null || value === "") return "—";
  const trimmed = String(value).trim();
  if (!/^-?\d+(?:\.\d+)?$/.test(trimmed)) return trimmed;
  if (!trimmed.includes(".")) return `${trimmed}.00`;
  const [integerPart, decimalPart] = trimmed.split(".");
  const stripped = decimalPart.replace(/0+$/, "");
  if (!stripped) return `${integerPart}.00`;
  return stripped.length === 1 ? `${integerPart}.${stripped}0` : `${integerPart}.${stripped}`;
}
