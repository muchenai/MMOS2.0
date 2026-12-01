export const validMoney = (value: string) => /^\d{1,16}(\.\d{1,2})?$/.test(value) && /[1-9]/.test(value);
export function moneyTotal(values: string[]) {
  const cents = values.reduce((sum, value) => {
    const [whole, part = ""] = value.split(".");
    return sum + BigInt(whole || "0") * 100n + BigInt(part.padEnd(2, "0"));
  }, 0n);
  return `${cents / 100n}.${String(cents % 100n).padStart(2, "0")}`;
}
export type TaxFields = { tax_basis?: "INCLUSIVE" | "EXCLUSIVE" | null; tax_amount?: string | null };
export function taxValues(values: { tax_basis?: TaxFields["tax_basis"]; tax_amount?: number | string | null }) {
  return { tax_basis: values.tax_basis ?? null, tax_amount: values.tax_basis === "INCLUSIVE" && values.tax_amount != null ? String(values.tax_amount) : null };
}

export const newRequestKey = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), (v) => v.toString(16).padStart(2, "0")).join("");
export const moneyRules = [{ required: true, message: "请输入金额" }, { validator: (_: unknown, value: string) => validMoney(String(value ?? "")) ? Promise.resolve() : Promise.reject(new Error("金额必须大于零，最多两位小数")) }];
