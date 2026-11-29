const decimal = /^(-?)(\d+)(?:\.(\d+))?$/;

/** Group an exact decimal for display without passing it through floating point. */
export function formatSummaryAmount(value: number | string): string {
  const match = decimal.exec(String(value));
  if (!match) return String(value);
  const [, sign, whole, fraction = ""] = match;
  return `${sign}${whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}.${fraction.padEnd(2, "0")}`;
}
