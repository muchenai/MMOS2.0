import { expect, it } from "vitest";
import { allocationTotal, cashCents, cashMoney } from "./cashMoney";

it("preserves cent precision for large amounts and exact allocations", () => {
  expect(cashCents("9999999999999999.99")).toBe(999999999999999999n);
  expect(cashMoney(allocationTotal(["0.10", "0.20"])!)).toBe("0.30");
  expect(cashMoney(cashCents("10000")! - allocationTotal(["6000", "3000"])!)).toBe("1000.00");
});

it("keeps missing, invalid and nonpositive allocations unavailable", () => {
  for (const value of [undefined, "", "-1", "NaN", "1.001", "10000000000000000"]) expect(cashCents(value)).toBeNull();
  expect(cashCents("0")).toBe(0n);
  expect(allocationTotal(["0"])).toBeNull();
  expect(allocationTotal(["1", ""])).toBeNull();
});
