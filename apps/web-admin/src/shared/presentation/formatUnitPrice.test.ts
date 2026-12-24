import { describe, expect, it } from "vitest";
import { formatUnitPrice } from "./formatUnitPrice";

describe("formatUnitPrice", () => {
  it("normalizes decimal precision to at least 2 decimals while preserving significant trailing digits", () => {
    expect(formatUnitPrice("1.000000")).toBe("1.00");
    expect(formatUnitPrice("12.500")).toBe("12.50");
    expect(formatUnitPrice("12.5")).toBe("12.50");
    expect(formatUnitPrice("0.012500")).toBe("0.0125");
    expect(formatUnitPrice("12.345678")).toBe("12.345678");
    expect(formatUnitPrice(3)).toBe("3.00");
    expect(formatUnitPrice(0)).toBe("0.00");
  });

  it("handles empty and non-numeric inputs safely", () => {
    expect(formatUnitPrice(null)).toBe("—");
    expect(formatUnitPrice(undefined)).toBe("—");
    expect(formatUnitPrice("")).toBe("—");
    expect(formatUnitPrice("无权限")).toBe("无权限");
  });
});
