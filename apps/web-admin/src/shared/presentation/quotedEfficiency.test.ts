import { describe, expect, it } from "vitest";
import {
  formatQuotedEfficiency,
  isValidQuotedEfficiency,
  quotedEfficiencyInput,
  quotedEfficiencyText,
  sameQuotedEfficiency,
} from "./quotedEfficiency";

describe("quotedEfficiency", () => {
  it("shows the stored decimal without trailing zeros and with the fixed unit", () => {
    expect(formatQuotedEfficiency("15.500000")).toBe("15.5");
    expect(formatQuotedEfficiency("20.000000")).toBe("20");
    expect(formatQuotedEfficiency("0.000001")).toBe("0.000001");
    expect(quotedEfficiencyText("12.500000")).toBe("12.5 件/人/小时");
  });

  it("shows empty values as 未填写 instead of 0", () => {
    expect(formatQuotedEfficiency(null)).toBeNull();
    expect(quotedEfficiencyText(null)).toBe("未填写");
    expect(quotedEfficiencyText("")).toBe("未填写");
  });

  it("accepts positive numbers within the unit price precision or an empty value", () => {
    for (const value of ["15", "15.5", "0.000001", "123456789012.123456", "", null, undefined]) {
      expect(isValidQuotedEfficiency(value)).toBe(true);
    }
    for (const value of ["0", "0.000", "-1", "十五", "15件", "1.1234567", "1234567890123"]) {
      expect(isValidQuotedEfficiency(value)).toBe(false);
    }
  });

  it("sends null to clear and compares stored and typed values numerically", () => {
    expect(quotedEfficiencyInput("  ")).toBeNull();
    expect(quotedEfficiencyInput(" 12.5 ")).toBe("12.5");
    expect(sameQuotedEfficiency("12.5", "12.500000")).toBe(true);
    expect(sameQuotedEfficiency(null, "")).toBe(true);
    expect(sameQuotedEfficiency("12.5", "20")).toBe(false);
  });
});
