/** Maximum single business input amount: 12 integer digits + 2 decimals (999,999,999,999.99). */
export const MAX_BUSINESS_MONEY_CENTS = 999_999_999_999_99n;

/** Parse CNY strings exactly; invalid or unknown values never become zero. */
export function cashCents(value: unknown): bigint | null {
  if (typeof value !== "string" || !/^(?:0|[1-9]\d{0,15})(?:\.\d{1,2})?$/.test(value)) return null;
  const [whole, fraction = ""] = value.split(".");
  return BigInt(whole) * 100n + BigInt(fraction.padEnd(2, "0"));
}

/** Parse user-entered non-negative CNY inputs with the 12-digit business cap and no leading zeros. */
export function cashInputCents(value: unknown): bigint | null {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  if (!/^(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?$/.test(trimmed)) return null;
  const [whole, fraction = ""] = trimmed.split(".");
  return BigInt(whole) * 100n + BigInt(fraction.padEnd(2, "0"));
}

export function cashMoney(cents: bigint): string {
  const sign = cents < 0n ? "-" : "";
  const absolute = cents < 0n ? -cents : cents;
  return `${sign}${absolute / 100n}.${String(absolute % 100n).padStart(2, "0")}`;
}

export function allocationTotal(values: string[]): bigint | null {
  let total = 0n;
  for (const value of values) {
    const cents = cashCents(value);
    if (cents === null || cents <= 0n) return null;
    total += cents;
  }
  return total;
}
