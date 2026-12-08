import type { FormInstance } from "antd";

const NON_NEGATIVE_MONEY = /^(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?$/;

export const validMoney = (value: string) => {
  const trimmed = value.trim();
  return NON_NEGATIVE_MONEY.test(trimmed) && /[1-9]/.test(trimmed);
};

export function parseMoneyCents(value: string | number | null | undefined): bigint | null {
  if (value == null) return null;
  const text = String(value).trim();
  if (!NON_NEGATIVE_MONEY.test(text)) return null;
  const [whole, part = ""] = text.split(".");
  return BigInt(whole) * 100n + BigInt(part.padEnd(2, "0"));
}

/** 价内税计算：验收金额 ÷ 1.06 × 0.06，BigInt 整数分精确四舍五入保留两位小数 */
export function calculateInclusiveTax(amount: string | number | null | undefined): string | null {
  const cents = parseMoneyCents(amount);
  if (cents == null) return null;
  // round_half_up(cents * 0.06 / 1.06) = floor((cents * 6 + 53) / 106)
  const taxCents = (cents * 6n + 53n) / 106n;
  return `${taxCents / 100n}.${String(taxCents % 100n).padStart(2, "0")}`;
}

export function moneyTotal(values: string[]) {
  const cents = values.reduce((sum, value) => {
    const [whole, part = ""] = value.split(".");
    return sum + BigInt(whole || "0") * 100n + BigInt(part.padEnd(2, "0"));
  }, 0n);
  return `${cents / 100n}.${String(cents % 100n).padStart(2, "0")}`;
}

export type TaxFields = { tax_basis?: "INCLUSIVE" | "EXCLUSIVE" | null; tax_amount?: string | null };

export function taxValues(values: { tax_basis?: TaxFields["tax_basis"]; tax_amount?: number | string | null }) {
  const basis = values.tax_basis ?? null;
  const rawTax = values.tax_amount == null ? "" : String(values.tax_amount).trim();
  return { tax_basis: basis, tax_amount: basis && rawTax !== "" ? rawTax : null };
}

export function initialTaxFields(
  batch?: { tax_basis?: TaxFields["tax_basis"]; tax_amount?: string | null; amount?: string | number | null } | null,
  defaultAmount?: string | number | null,
): { tax_basis: "INCLUSIVE" | "EXCLUSIVE"; tax_amount: string | null } {
  if (batch?.tax_basis) {
    return {
      tax_basis: batch.tax_basis,
      tax_amount: batch.tax_amount != null && String(batch.tax_amount).trim() !== "" ? String(batch.tax_amount).trim() : null,
    };
  }
  const amount = batch ? batch.amount : defaultAmount;
  return { tax_basis: "INCLUSIVE", tax_amount: calculateInclusiveTax(amount) };
}

export type TaxFormValues = {
  tax_basis?: TaxFields["tax_basis"];
  tax_amount?: string | number | null;
  amount?: string | number | null;
};

export function syncTaxFormOnChange(
  form: FormInstance,
  changedValues: Partial<TaxFormValues>,
  allValues: Partial<TaxFormValues>,
  fixedAmount?: string | number | null,
) {
  const effectiveAmount = fixedAmount !== undefined ? fixedAmount : allValues.amount;
  if ("tax_basis" in changedValues) {
    if (changedValues.tax_basis === "INCLUSIVE") {
      const nextTax = calculateInclusiveTax(effectiveAmount);
      form.setFields([{ name: "tax_amount", value: nextTax ?? undefined, errors: [] }]);
    } else if (changedValues.tax_basis === "EXCLUSIVE") {
      form.setFields([{ name: "tax_amount", value: undefined, errors: [] }]);
    }
    return;
  }
  if ("amount" in changedValues && allValues.tax_basis === "INCLUSIVE") {
    const nextTax = calculateInclusiveTax(effectiveAmount);
    form.setFields([{ name: "tax_amount", value: nextTax ?? undefined, errors: [] }]);
  }
}

export const newRequestKey = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), (v) => v.toString(16).padStart(2, "0")).join("");
export const moneyRules = [
  { required: true, message: "请输入金额" },
  {
    validator: (_: unknown, value: string) => {
      const text = value == null ? "" : String(value).trim();
      if (!text) return Promise.resolve();
      return validMoney(text)
        ? Promise.resolve()
        : Promise.reject(new Error("金额必须大于零，不支持前导零，最多 12 位整数和 2 位小数"));
    },
  },
];
