import { describe, expect, it } from "vitest";
import { parseRequirementSnapshot } from "./snapshot";

describe("parseRequirementSnapshot", () => {
  it("returns the nested requirement when version is numeric", () => {
    const result = parseRequirementSnapshot({
      project_name: "语音项目",
      requirement: { version: 3, name: "语音需求" },
    });

    expect(result).toEqual({ version: 3, name: "语音需求" });
  });

  it.each([
    {},
    { requirement: null },
    { requirement: "invalid" },
    { requirement: { version: "3" } },
  ])("rejects malformed snapshots without throwing", (snapshot) => {
    expect(parseRequirementSnapshot(snapshot)).toBeNull();
  });
});
