const currencyAmountFormat = new Intl.NumberFormat("zh-CN", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

const plainTwoDecimalsFormat = new Intl.NumberFormat("zh-CN", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
  useGrouping: false,
});

function isDecimalString(value: string): value is `${number}` {
  return /^-?\d+(?:\.\d+)?$/.test(value);
}

/** Format a monetary amount with thousand separators and two decimal places without floating-point loss. */
export function formatAmount(value: unknown, fallback = "—"): string {
  if (value === null || value === undefined || value === "") return fallback;
  const raw = String(value).trim();
  if (!raw) return fallback;
  const normalized = raw.replace(/,/g, "");
  return isDecimalString(normalized) ? currencyAmountFormat.format(normalized) : raw;
}

/** Format a decimal rate to exactly two decimal places without thousand separators. */
export function formatFixedTwoDecimals(value: unknown, fallback = "—"): string {
  if (value === null || value === undefined || value === "") return fallback;
  const raw = String(value).trim();
  if (!raw) return fallback;
  const normalized = raw.replace(/,/g, "");
  return isDecimalString(normalized) ? plainTwoDecimalsFormat.format(normalized) : raw;
}
