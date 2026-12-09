import { describe, expect, it } from "vitest";
import { exclusiveSelection, validHttpUrl, validateRecruitmentDates } from "./formRules";

describe("recruitment request validation", () => {
  it("makes unlimited mutually exclusive with the most recently selected option", () => {
    expect(exclusiveSelection(["本科", "不限"])).toEqual(["不限"]);
    expect(exclusiveSelection(["不限", "本科"])).toEqual(["本科"]);
    expect(exclusiveSelection(undefined)).toEqual([]);
  });
  it("accepts only HTTP(S) document links", () => {
    expect(validHttpUrl("https://example.com/doc")).toBe(true);
    expect(validHttpUrl("https://192.168.1.10/doc")).toBe(true);
    expect(validHttpUrl("http://localhost/doc")).toBe(false);
    expect(validHttpUrl("https://intranet/doc")).toBe(false);
    expect(validHttpUrl("javascript:alert(1)")).toBe(false);
    expect(validHttpUrl("not a link")).toBe(false);
  });
  it("keeps the entire deadline day valid and rejects inverted dates", () => {
    expect(validateRecruitmentDates("2026-11-11", "2026-11-11", "2026-11-11")).toBeUndefined();
    expect(validateRecruitmentDates("2026-11-12", "2026-11-11", "2026-11-11")).toBe("截止入项时间不得早于最早入项时间");
    expect(validateRecruitmentDates("2026-11-01", "2026-11-10", "2026-11-11")).toBe("截止入项时间不得早于今天");
  });
});
