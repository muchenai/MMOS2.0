import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { trialFixture } from "../../test/fixtures";
import { TrialOverview } from "./TrialOverview";

it("shows responsibility in the saved review and immutable result history", async () => {
  render(<AppProviders><TrialOverview trial={{ ...trialFixture, flow_revision: 7, responsibility: "客户方", result: "FAILURE", failure_reason: "需求有误", revisions: [{ ...trialFixture, action: "", revision: 1, result: "FAILURE", failure_reason: "需求有误", responsibility: "历史责任方", lessons_learned: "", improvement_actions: "", material_url: "https://example.com/review", is_correction: false, reason: "登记试标结果", recorded_by_id: 1, recorded_by_name: "PM", recorded_at: "2026-10-23T10:00:00+08:00" }] }} /></AppProviders>);
  fireEvent.click(screen.getByRole("tab", { name: "失败复盘" }));
  expect(await screen.findByText("客户方")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "结果历史（1）" }));
  expect(await screen.findByText("历史责任方")).toBeInTheDocument();
});
