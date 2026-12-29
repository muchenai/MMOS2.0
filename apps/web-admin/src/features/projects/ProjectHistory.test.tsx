import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ProjectHistory } from "./ProjectHistory";
import { HistoricalImportEvidence } from "./HistoricalImportEvidence";

it("keeps retired external reviews readable in status history only", () => {
  render(<AppProviders><ProjectHistory history={{
    project_origin: "NATIVE", application: null, operations: [],
    statuses: [{ history_id: 1, from_status: "TRIAL_FAILURE_REVIEW", to_status: "ENDED",
      changed_by_id: null, changed_by_name: "系统", changed_at: "2026-12-28T00:00:00Z", reason: "外因流程调整" }],
  }} /></AppProviders>);
  expect(screen.getByText("外因确认（历史）")).toBeVisible();
  expect(screen.getByText("试标失败已结束")).toBeVisible();
  expect(screen.queryByText("未知状态")).not.toBeInTheDocument();
});

it("shows only supplied import fields in the related records tab", () => {
  const { rerender } = render(<HistoricalImportEvidence compact metadata={undefined} />);
  expect(screen.queryByText("导入批次")).not.toBeInTheDocument();
  expect(screen.getByText(/历史流程完成情况无法核实/)).toBeVisible();
  rerender(<HistoricalImportEvidence compact metadata={{ batch_id: 17, source_label: "导入清单" }} />);
  expect(screen.getByText("17")).toBeVisible();
  expect(screen.getByText("导入清单")).toBeVisible();
  expect(screen.queryByText("原项目编号")).not.toBeInTheDocument();
});

it("labels failed output source validation and retains its safe reason", () => {
  render(<AppProviders><ProjectHistory history={{
    project_origin: "NATIVE", application: null, statuses: [],
    operations: [{ id: 1, actor_id: 1, actor_name: "配置人员", action: "project.output_source_validation_failed",
      before: {}, after: { source_kind: "FEISHU", error_code: "output_headers_not_found", missing_columns: ["日期"] },
      reason: "前100行未找到可识别的产出表头，请检查表格结构", created_at: "2026-11-04T00:00:00Z" }],
  }} /></AppProviders>);
  expect(screen.getByText("产出来源校验失败")).toBeVisible();
  expect(screen.getByText("前100行未找到可识别的产出表头，请检查表格结构")).toBeVisible();
  expect(screen.queryByText("project.output_source_validation_failed")).not.toBeInTheDocument();
});

it("shows historical import evidence without inventing an application", () => {
  render(<ProjectHistory snapshotOnly history={{ project_origin: "HISTORICAL_IMPORT", historical_import_metadata: { batch_id: 3, row_key: "source-row-7", source_url: "https://example.com/history", source_label: "合成历史清单", original_project_code: "HISTORY-7" }, application: null, statuses: [], operations: [] }} />);
  expect(screen.getByText("历史项目导入")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "合成历史清单" })).toHaveAttribute("href", "https://example.com/history");
  expect(screen.getByText("HISTORY-7")).toBeInTheDocument();
  expect(screen.queryByText("创建申请快照")).not.toBeInTheDocument();
  expect(screen.getByText("历史资料未提供")).toBeInTheDocument();
});

it("shows every PA and QA identity in array audit changes while keeping old scalar history readable", () => {
  render(<ProjectHistory history={{ project_origin: "NATIVE", application: null, statuses: [], operations: [{ id: 1, actor_id: 1, actor_name: "配置人员", action: "project.updated", created_at: "2026-10-20T00:00:00Z", reason: "人员调整",
    before: { pa_id: 1, pa_name: "原PA", qa_lead_ids: [] },
    after: { pa_ids: [2, 3], pa_people: [{ id: 2, name: "同名人员", employee_no: "E002" }, { id: 3, name: "同名人员", employee_no: "E003" }], qa_lead_ids: [3], qa_lead_people: [{ id: 3, name: "同名人员", employee_no: "E003" }] },
  }] }} />);
  expect(screen.getByText(/PA：.*原PA.*同名人员.*E002.*同名人员.*E003/)).toBeVisible();
  expect(screen.getByText(/QA 负责人：.*同名人员.*E003/)).toBeVisible();
  expect(screen.queryByText(/人员 #/)).not.toBeInTheDocument();
});

it("reads a typed child creation snapshot without inventing a missing requirement warning", () => {
  render(<ProjectHistory snapshotOnly history={{ project_origin: "NATIVE", application: { routing_mode: "LEGACY", assignment_version: 0, can_reassign: false, can_view_project: true, can_view_parent_project: true, id: 2, actor_id: 1, actor_name: "合成发起人", created_at: "2026-10-01T00:00:00Z", source: "ERP_WEB", status: "APPROVED", version: 1, reviews: [], snapshot: { project_type: "SUBPROJECT", project_name: "合成子项目", main_project_name: "合成父项目", pm_name: "合成创建PM" } }, statuses: [], operations: [] }} />);
  expect(screen.queryByText("原始需求资料不完整")).not.toBeInTheDocument();
  expect(screen.getByText("子项目立项无需来源需求或试标")).toBeInTheDocument();
});

it("shows operator names and both PM names instead of numeric user references", () => {
  const time = "2026-10-08T01:00:00Z";
  render(<AppProviders><ProjectHistory history={{
    project_origin: "NATIVE",
    application: { routing_mode: "LEGACY", assignment_version: 0, can_reassign: false, can_view_project: true, can_view_parent_project: true, id: 1, actor_id: 10001, actor_name: "创建人员", created_at: time,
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
