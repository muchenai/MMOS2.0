import { describe, expect, it } from "vitest";
import { formatAmount, formatFixedTwoDecimals } from "./formatAmount";

describe("formatAmount", () => {
  it("formats numeric amounts with thousand separators and two decimals", () => {
    expect(formatAmount("8000.00")).toBe("8,000.00");
    expect(formatAmount("17280.00")).toBe("17,280.00");
    expect(formatAmount("60000.00")).toBe("60,000.00");
    expect(formatAmount("0")).toBe("0.00");
    expect(formatAmount(8751.9)).toBe("8,751.90");
    expect(formatAmount("-1234.5")).toBe("-1,234.50");
    expect(formatAmount("1,200.5")).toBe("1,200.50");
    expect(formatAmount("100000000000000.01")).toBe("100,000,000,000,000.01");
    expect(formatAmount("999999999999999999999999.995")).toBe("1,000,000,000,000,000,000,000,000.00");
  });

  it("handles empty and non-numeric values safely", () => {
    expect(formatAmount(null)).toBe("—");
    expect(formatAmount(undefined, "未提供")).toBe("未提供");
    expect(formatAmount("", "未提供")).toBe("未提供");
    expect(formatAmount("   ")).toBe("—");
    expect(formatAmount("无权限")).toBe("无权限");
  });
});

describe("formatFixedTwoDecimals", () => {
  it("formats decimal rates to two decimals without thousand separators", () => {
    expect(formatFixedTwoDecimals("45.43375")).toBe("45.43");
    expect(formatFixedTwoDecimals("64.6875")).toBe("64.69");
    expect(formatFixedTwoDecimals("100.32")).toBe("100.32");
    expect(formatFixedTwoDecimals("12.5")).toBe("12.50");
    expect(formatFixedTwoDecimals("1200")).toBe("1200.00");
    expect(formatFixedTwoDecimals("0.000000")).toBe("0.00");
  });

  it("handles empty and non-numeric values safely", () => {
    expect(formatFixedTwoDecimals(null)).toBe("—");
    expect(formatFixedTwoDecimals("", "待补价")).toBe("待补价");
    expect(formatFixedTwoDecimals("无权限")).toBe("无权限");
  });
});
