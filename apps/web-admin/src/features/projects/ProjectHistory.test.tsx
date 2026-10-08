import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ProjectHistory } from "./ProjectHistory";

it("shows operator names and both PM names instead of numeric user references", () => {
  const time = "2026-10-08T01:00:00Z";
  render(<AppProviders><ProjectHistory history={{
    application: { id: 1, actor_id: 10001, actor_name: "创建人员", created_at: time,
      source: "ERP_WEB", status: "APPROVED", version: 1, reviews: [],
      snapshot: { project_name: "姓名展示项目", pm_id: 20001, pm_name: "原项目经理" } },
    statuses: [{ history_id: 1, from_status: "TRIAL", to_status: "QUOTING",
      changed_by_id: 10002, changed_by_name: "状态登记人员", changed_at: time, reason: "通过" }],
    operations: [{ id: 1, actor_id: 10003, actor_name: "经营治理人员", action: "project.reassigned",
      before: { pm_id: 20001, pm_name: "原项目经理" },
      after: { pm_id: 20002, pm_name: "新项目经理" }, reason: "交接", created_at: time }],
  }} /></AppProviders>);
  expect(screen.getByText("创建人员")).toBeInTheDocument();
  expect(screen.getByText("状态登记人员")).toBeInTheDocument();
  expect(screen.getByText("经营治理人员")).toBeInTheDocument();
  expect(screen.getByText(/原项目经理.*新项目经理/)).toBeInTheDocument();
  expect(screen.queryByText("10001")).not.toBeInTheDocument();
  expect(screen.queryByText("20001")).not.toBeInTheDocument();
  expect(screen.queryByText(/用户编号|人员编号/)).not.toBeInTheDocument();
});
