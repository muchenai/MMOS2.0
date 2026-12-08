import { expect, it } from "vitest";
import { calculateInclusiveTax, initialTaxFields, moneyTotal, newRequestKey, parseMoneyCents, taxValues, validMoney } from "./validation";

it("validates positive CNY values without floating point rounding", () => {
  expect(validMoney("0.01")).toBe(true);
  expect(validMoney("999999999999.99")).toBe(true);
  expect(validMoney("00010.50")).toBe(false);
  expect(validMoney("1000000000000.00")).toBe(false);
  expect(validMoney("1.001")).toBe(false);
  expect(validMoney("0")).toBe(false);
  expect(validMoney("-2")).toBe(false);
  expect(moneyTotal(["0.10", "0.20"])).toBe("0.30");
});

it("creates request keys with HTTP-compatible random values", () => {
  expect(newRequestKey()).toMatch(/^[a-f0-9]{32}$/);
  expect(newRequestKey()).not.toBe(newRequestKey());
});

it("parses non-negative money into exact integer cents", () => {
  expect(parseMoneyCents("0")).toBe(0n);
  expect(parseMoneyCents("0.00")).toBe(0n);
  expect(parseMoneyCents("106000.5")).toBe(10600050n);
  expect(parseMoneyCents("999999999999.99")).toBe(99999999999999n);
  expect(parseMoneyCents("9999999999999999.99")).toBeNull();
  expect(parseMoneyCents("00010.50")).toBeNull();
  expect(parseMoneyCents("-1")).toBeNull();
  expect(parseMoneyCents("1.234")).toBeNull();
  expect(parseMoneyCents("")).toBeNull();
  expect(parseMoneyCents(null)).toBeNull();
});

it("calculates 6% tax-inclusive amount accurately with BigInt rounding", () => {
  expect(calculateInclusiveTax("0")).toBe("0.00");
  expect(calculateInclusiveTax("0.00")).toBe("0.00");
  expect(calculateInclusiveTax("106000")).toBe("6000.00");
  expect(calculateInclusiveTax("100")).toBe("5.66");
  expect(calculateInclusiveTax("10")).toBe("0.57");
  expect(calculateInclusiveTax("1")).toBe("0.06");
  expect(calculateInclusiveTax("0.01")).toBe("0.00");
  expect(calculateInclusiveTax("0.09")).toBe("0.01");
  expect(calculateInclusiveTax("999999999999.99")).toBe("56603773584.91");
  expect(calculateInclusiveTax("9999999999999999.99")).toBeNull();
  expect(calculateInclusiveTax("")).toBeNull();
  expect(calculateInclusiveTax("-100")).toBeNull();
  expect(calculateInclusiveTax("abc")).toBeNull();
});

it("serializes tax values for both inclusive and optional exclusive modes", () => {
  expect(taxValues({ tax_basis: "INCLUSIVE", tax_amount: "6000.00" })).toEqual({ tax_basis: "INCLUSIVE", tax_amount: "6000.00" });
  expect(taxValues({ tax_basis: "EXCLUSIVE", tax_amount: "" })).toEqual({ tax_basis: "EXCLUSIVE", tax_amount: null });
  expect(taxValues({ tax_basis: "EXCLUSIVE", tax_amount: "  " })).toEqual({ tax_basis: "EXCLUSIVE", tax_amount: null });
  expect(taxValues({ tax_basis: "EXCLUSIVE", tax_amount: "6000.00" })).toEqual({ tax_basis: "EXCLUSIVE", tax_amount: "6000.00" });
  expect(taxValues({ tax_basis: null, tax_amount: "10.00" })).toEqual({ tax_basis: null, tax_amount: null });
});

it("initializes tax fields defaulting to inclusive only when tax_basis is missing", () => {
  expect(initialTaxFields(undefined, "0")).toEqual({ tax_basis: "INCLUSIVE", tax_amount: "0.00" });
  expect(initialTaxFields(undefined, undefined)).toEqual({ tax_basis: "INCLUSIVE", tax_amount: null });
  expect(initialTaxFields({ tax_basis: null, tax_amount: null, amount: "106000.00" })).toEqual({ tax_basis: "INCLUSIVE", tax_amount: "6000.00" });
  expect(initialTaxFields({ tax_basis: "INCLUSIVE", tax_amount: "5500.00", amount: "106000.00" })).toEqual({ tax_basis: "INCLUSIVE", tax_amount: "5500.00" });
  expect(initialTaxFields({ tax_basis: "EXCLUSIVE", tax_amount: null, amount: "100000.00" })).toEqual({ tax_basis: "EXCLUSIVE", tax_amount: null });
  expect(initialTaxFields({ tax_basis: "EXCLUSIVE", tax_amount: "6000.00", amount: "100000.00" })).toEqual({ tax_basis: "EXCLUSIVE", tax_amount: "6000.00" });
});
