/** Presentation only: preserve exact decimal strings, including large balances. */
export function formatCashDisplay(value: string | null | undefined): string {
  if (value == null) return "—";
  if (!/^-?\d+(?:\.\d+)?$/.test(value)) return value;
  const [whole, fraction = ""] = value.split(".");
  return `${whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}.${fraction.padEnd(2, "0")}`;
}
