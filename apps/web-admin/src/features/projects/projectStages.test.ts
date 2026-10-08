import { expect, it } from "vitest";
import { projectStageItems } from "./projectStages";

it("does not claim earlier phases are complete just because a project is closed", () => {
  const items = projectStageItems({ project_id: 8, status: "CLOSED" });
  expect(items.filter((item) => item.tone === "complete").map((item) => item.key)).toEqual(["initiation", "closure"]);
  expect(items.find((item) => item.key === "acceptance")?.tone).toBe("pending");
});

it("distinguishes failed trial retrospective from a successfully completed trial", () => {
  const failed = projectStageItems({ project_id: 8, status: "RETROSPECTIVE" });
  expect(failed.find((item) => item.key === "trial")).toMatchObject({ tone: "error", href: "/trials/8", stateLabel: "试标失败，复盘中" });
  const passed = projectStageItems({ project_id: 8, status: "QUOTING" });
  expect(passed.find((item) => item.key === "trial")?.tone).toBe("complete");
  expect(passed.find((item) => item.key === "quotation")?.tone).toBe("active");
});

it.each(["VOIDED", "CANCELLED", "ENDED"] as const)("does not turn %s into successful closure or ongoing work", (status) => {
  const items = projectStageItems({ project_id: 8, status });
  expect(items.some((item) => item.tone === "active")).toBe(false);
  expect(items.find((item) => item.key === "closure")?.tone).toBe("pending");
});

it("keeps the failed trial visible after its retrospective ends the project", () => {
  const trial = projectStageItems({ project_id: 8, status: "ENDED" }).find((item) => item.key === "trial");
  expect(trial).toMatchObject({ tone: "error", stateLabel: "试标失败，复盘已完成", href: "/trials/8" });
});

it("links new waiting-quote projects to quotations and keeps successful trial evidence", () => {
  const items = projectStageItems({ project_id: 8, status: "WAITING_QUOTE" });
  expect(items.find(item => item.key === "quotation")).toMatchObject({ tone: "active", href: "/quotations/8" });
  expect(items.find(item => item.key === "trial")).toMatchObject({ tone: "complete", href: "/trials/8" });
});
