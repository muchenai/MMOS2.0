/** Parse CNY strings exactly; invalid or unknown values never become zero. */
export function cashCents(value: unknown): bigint | null {
  if (typeof value !== "string" || !/^\d{1,16}(?:\.\d{1,2})?$/.test(value)) return null;
  const [whole, fraction = ""] = value.split(".");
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
