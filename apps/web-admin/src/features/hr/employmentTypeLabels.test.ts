import { describe, expect, it } from "vitest";
import { employmentTypeLabel, onboardingContractTypePreview } from "./employmentTypeLabels";

describe("employmentTypeLabels", () => {
  it("maps 实习转全职 to 劳动合同 in onboarding contract preview", () => {
    expect(onboardingContractTypePreview("实习转全职")).toBe("劳动合同");
    expect(onboardingContractTypePreview(" 实习转全职 ")).toBe("劳动合同");
    expect(onboardingContractTypePreview("FULL_TIME")).toBe("劳动合同");
    expect(onboardingContractTypePreview("在校实习生")).toBe("实习生协议");
    expect(onboardingContractTypePreview("往届实习生")).toBe("兼职劳务合同");
  });

  it("preserves raw Chinese employment type label while translating enum codes", () => {
    expect(employmentTypeLabel("实习转全职")).toBe("实习转全职");
    expect(employmentTypeLabel("FULL_TIME")).toBe("全职");
    expect(employmentTypeLabel("STUDENT_INTERN")).toBe("在校实习生");
    expect(employmentTypeLabel("  ")).toBeNull();
  });
});
