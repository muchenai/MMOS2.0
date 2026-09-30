import { expect, it } from "vitest";
import { moneyTotal, validMoney, newRequestKey } from "./validation";
it("validates positive CNY values without floating point rounding", () => {
  expect(validMoney("0.01")).toBe(true);
  expect(validMoney("1.001")).toBe(false);
  expect(validMoney("0")).toBe(false);
  expect(validMoney("-2")).toBe(false);
  expect(moneyTotal(["0.10", "0.20"])).toBe("0.30");
});
it("creates request keys with HTTP-compatible random values", () => {
  expect(newRequestKey()).toMatch(/^[a-f0-9]{32}$/);
  expect(newRequestKey()).not.toBe(newRequestKey());
});
