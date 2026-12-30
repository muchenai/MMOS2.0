import { expect, it } from "vitest";
import { projectStageItems } from "./projectStages";

it.each(["WAITING_START", "OPERATING", "PAUSED", "CLOSED"] as const)(
  "uses the actual trial status without project history in %s", status => {
    const project = { project_id: 299, status, can_view_trial: true, trial_status: "SUCCEEDED" };
    expect(projectStageItems(project).find(item => item.key === "trial")).toMatchObject({
      tone: "complete", stateLabel: "试标成功", href: "/trials/299",
    });
    expect(projectStageItems({ ...project, can_view_trial: false }).find(item => item.key === "trial"))
      .toMatchObject({ tone: "pending", stateLabel: "无查看权限" });
    expect(projectStageItems({ ...project, requires_trial: false }).find(item => item.key === "trial"))
      .toMatchObject({ tone: "inapplicable" });
  },
);

it("distinguishes missing, failed and in-progress records from an inferred success", () => {
  const stage = (trial_status: string | null) => projectStageItems(
    { project_id: 299, can_view_trial: true, status: "OPERATING", trial_status },
    [{ history_id: 1, from_status: "TRIAL", to_status: "QUOTING" }],
  ).find(item => item.key === "trial");
  expect(stage(null)).toMatchObject({ tone: "pending", stateLabel: "暂无试标记录" });
  expect(stage("FAILED")).toMatchObject({ tone: "error", href: "/trials/299" });
  expect(stage("IN_PROGRESS")).toMatchObject({ tone: "active", href: "/trials/299" });
});

it("does not treat imported operating status as historical approval evidence", () => {
  const items = projectStageItems({ project_id: 9, status: "OPERATING", project_origin: "HISTORICAL_IMPORT" });
  for (const key of ["initiation", "trial", "quotation"]) {
    expect(items.find(item => item.key === key)).toMatchObject({ tone: "pending", stateLabel: "历史资料未提供" });
  }
  expect(items.find(item => item.key === "execution")).toMatchObject({ tone: "active", stateLabel: "进行中" });
});

it("marks child trial inapplicable and embedded quote confirmed without fake historical trial evidence", () => {
  const stages = projectStageItems({ project_id: 12, status: "OPERATING", project_type: "SUBPROJECT", non_applicable_stages: ["TRIAL", "REQUIREMENT", "QUOTATION_REVIEW"] });
  expect(stages.find(stage => stage.key === "trial")).toMatchObject({ tone: "inapplicable", stateLabel: "不适用", href: "/projects/12" });
  expect(stages.find(stage => stage.key === "quotation")).toMatchObject({ stateLabel: "随立项确认", tone: "complete", href: "/quotations/12" });
});

it("preserves completed trial and quotation from history while execution is paused", () => {
  const items = projectStageItems({ project_id: 8, status: "PAUSED" }, [
    { history_id: 2, from_status: "QUOTING", to_status: "ESTABLISHED" },
    { history_id: 1, from_status: "TRIAL", to_status: "QUOTING" },
    { history_id: 3, from_status: "ESTABLISHED", to_status: "OPERATING" },
  ]);
  expect(items.find(item => item.key === "trial")?.tone).toBe("complete");
  expect(items.find(item => item.key === "quotation")?.tone).toBe("complete");
  expect(items.find(item => item.key === "execution")).toMatchObject({ tone: "paused", stateLabel: "已暂停" });
  expect(items.find(item => item.key === "acceptance")?.tone).toBe("pending");
});

it("marks final acceptance complete but does not invent settled invoices", () => {
  const items = projectStageItems({ project_id: 8, status: "DELIVERY_COMPLETED" });
  expect(items.find(item => item.key === "execution")?.tone).toBe("complete");
  expect(items.find(item => item.key === "acceptance")?.tone).toBe("complete");
  expect(items.find(item => item.key === "settlement")?.tone).toBe("pending");
});

it("does not claim earlier phases are complete just because a project is closed", () => {
  const items = projectStageItems({ project_id: 8, can_view_trial: true, status: "CLOSED" });
  expect(items.filter((item) => item.tone === "complete").map((item) => item.key)).toEqual(["initiation", "closure"]);
  expect(items.find((item) => item.key === "acceptance")?.tone).toBe("pending");
});

it.each(["DELIVERY_COMPLETED", "SETTLING"])("marks settlement complete when %s transitions to normal project closure", (from_status) => {
  const items = projectStageItems({ project_id: 8, status: "CLOSED" }, [
    { history_id: 1, from_status, to_status: "CLOSED" },
  ]);
  expect(items.find(item => item.key === "settlement")).toMatchObject({ tone: "complete", stateLabel: "已完成" });
  expect(items.find(item => item.key === "closure")).toMatchObject({ tone: "complete", stateLabel: "项目结束" });
  expect(items.find(item => item.key === "trial")?.tone).toBe("pending");
});

it("clears previous settlement and closure after an invoice reversal returns the project to delivery completed", () => {
  const items = projectStageItems({ project_id: 8, status: "DELIVERY_COMPLETED" }, [
    { history_id: 2, from_status: "CLOSED", to_status: "DELIVERY_COMPLETED" },
    { history_id: 1, from_status: "DELIVERY_COMPLETED", to_status: "CLOSED" },
  ]);
  expect(items.find(item => item.key === "acceptance")?.tone).toBe("complete");
  expect(items.find(item => item.key === "settlement")?.tone).toBe("pending");
  expect(items.find(item => item.key === "closure")?.tone).toBe("pending");
});

it("restores completed settlement when billing closes the project again after a reversal", () => {
  const items = projectStageItems({ project_id: 8, status: "CLOSED" }, [
    { history_id: 1, from_status: "DELIVERY_COMPLETED", to_status: "CLOSED" },
    { history_id: 2, from_status: "CLOSED", to_status: "DELIVERY_COMPLETED" },
    { history_id: 3, from_status: "DELIVERY_COMPLETED", to_status: "CLOSED" },
  ]);
  expect(items.find(item => item.key === "settlement")?.tone).toBe("complete");
  expect(items.find(item => item.key === "closure")?.tone).toBe("complete");
});

it("distinguishes failed trial retrospective from a successfully completed trial", () => {
  const failed = projectStageItems({ project_id: 8, can_view_trial: true, status: "RETROSPECTIVE" });
  expect(failed.find((item) => item.key === "trial")).toMatchObject({ tone: "error", href: "/trials/8", stateLabel: "试标失败，复盘中" });
  const passed = projectStageItems({ project_id: 8, can_view_trial: true, status: "QUOTING" });
  expect(passed.find((item) => item.key === "trial")?.tone).toBe("complete");
  expect(passed.find((item) => item.key === "quotation")?.tone).toBe("active");
});

it.each(["VOIDED", "CANCELLED", "ENDED"] as const)("does not turn %s into successful closure or ongoing work", (status) => {
  const items = projectStageItems({ project_id: 8, can_view_trial: true, status });
  expect(items.some((item) => item.tone === "active")).toBe(false);
  expect(items.find((item) => item.key === "closure")?.tone).toBe("pending");
});

it("keeps the failed trial visible after its retrospective ends the project", () => {
  const trial = projectStageItems({ project_id: 8, can_view_trial: true, status: "ENDED" }).find((item) => item.key === "trial");
  expect(trial).toMatchObject({ tone: "error", stateLabel: "试标失败已结束", href: "/trials/8" });
});

it("links new waiting-quote projects to quotations and keeps successful trial evidence", () => {
  const items = projectStageItems({ project_id: 8, status: "WAITING_QUOTE" });
  expect(items.find(item => item.key === "quotation")).toMatchObject({ tone: "active", href: "/quotations/8" });
  expect(items.find(item => item.key === "trial")).toMatchObject({ tone: "complete", href: "/trials/8" });
});
it("keeps the trial link inside project records when trial access is absent", () => {
  const trial = projectStageItems({ project_id: 8, status: "TRIAL", can_view_trial: false }).find((item) => item.key === "trial");
  expect(trial?.href).toBe("/projects/8/stages/trial");
});


it("shows waiting startup after quotation without inventing acceptance", () => {
  const items = projectStageItems({ project_id: 8, status: "WAITING_START" });
  expect(items.find(item => item.key === "quotation")?.tone).toBe("complete");
  expect(items.find(item => item.key === "execution")).toMatchObject({ tone: "waiting-start", stateLabel: "待启动" });
  expect(items.find(item => item.key === "acceptance")?.tone).toBe("pending");
});

it.each(["STAGE_DELIVERED", "FINAL_DELIVERED"] as const)("shows %s as delivered rather than accepted", status => {
  const items = projectStageItems({ project_id: 8, status });
  expect(items.find(item => item.key === "execution")?.tone).toBe("complete");
  expect(items.find(item => item.key === "acceptance")?.tone).toBe("pending");
});

it.each(["QUOTING", "WAITING_QUOTE"] as const)("marks quotation complete when %s transitions directly to OPERATING", (from_status) => {
  const items = projectStageItems({ project_id: 8, status: "OPERATING" }, [
    { history_id: 1, from_status: "TRIAL", to_status: "WAITING_QUOTE" },
    { history_id: 2, from_status, to_status: "OPERATING" },
  ]);
  expect(items.find(item => item.key === "trial")).toMatchObject({ tone: "complete", stateLabel: "已完成" });
  expect(items.find(item => item.key === "quotation")).toMatchObject({ tone: "complete", stateLabel: "已完成", href: "/quotations/8" });
  expect(items.find(item => item.key === "execution")).toMatchObject({ tone: "active", stateLabel: "进行中" });
});


it("keeps deferred pricing separate from the running project and from the trial choice", () => {
  const current = {project_id: 29, status: "OPERATING" as const, requires_trial: false, quotation_timing: "DEFERRED_BEFORE_ACCEPTANCE", pending_deferred_price: true};
  const stages = projectStageItems(current);
  expect(stages.find(s => s.key === "trial")?.tone).toBe("inapplicable");
  expect(stages.find(s => s.key === "quotation")?.stateLabel).toBe("待补报价");
  expect(stages.find(s => s.key === "execution")?.tone).toBe("active");
  expect(projectStageItems({...current,pending_deferred_price:false}).find(s => s.key === "quotation")?.tone).toBe("complete");
});
