import { describe, expect, it } from "vitest";
import { sourceDiagnostic } from "./presentation";

describe("sourceDiagnostic", () => {
  it("asks finance to verify a changed commission attachment", () => {
    expect(sourceDiagnostic("part_time_attachment_changed")).toBe("发佣附件已变更，请财务核对");
  });
});
