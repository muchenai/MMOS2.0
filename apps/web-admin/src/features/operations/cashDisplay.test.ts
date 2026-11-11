import { expect, it } from "vitest";
import { formatCashDisplay } from "./cashDisplay";
it("formats exact signed currency strings without floating point rounding", () => {
  expect(formatCashDisplay("1234567890123456.78")).toBe("1,234,567,890,123,456.78");
  expect(formatCashDisplay("-1200.50")).toBe("-1,200.50");
  expect(formatCashDisplay("0")).toBe("0.00");
  expect(formatCashDisplay(null)).toBe("—");
});
