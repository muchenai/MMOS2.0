import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import type { Schema } from "./api";
import { AssignmentImpact } from "./AssignmentImpact";

const impact: Schema["CompanyAssignmentPreview"] = {
  person_id: 7, assignment_version: 1, authorization_revision: 2, preview_token: "test-preview",
  before: { company_id: 1, department_id: 2, position_id: null, manager_id: null },
  after: { company_id: 1, department_id: 3, position_id: null, manager_id: null },
  login_ready: true,
  operations_before: [{ permission_code: "hr.view_people", effective_scope: "all" }],
  operations_after: [{ permission_code: "hr.view_people", effective_scope: "restricted" }],
  potential_permissions: [],
};

it("does not label restricted effective access as all or self", () => {
  render(<AppProviders><AssignmentImpact impact={impact} /></AppProviders>);
  const row = screen.getByText("hr.view_people").closest("tr")!;
  expect(within(row).getByText("全部")).toBeInTheDocument();
  expect(within(row).getByText("限定部门 / 人员范围")).toBeInTheDocument();
  expect(within(row).queryByText("本人")).not.toBeInTheDocument();
});

it("labels potential department and people access without claiming it is effective", () => {
  render(<AppProviders><AssignmentImpact impact={{ ...impact,
    login_ready: false, operations_before: [], operations_after: [],
    potential_permissions: [
      { permission_code: "hr.view_people", scope: "department_tree" },
      { permission_code: "hr.view_assignment_history", scope: "people" },
    ],
  }} /></AppProviders>);
  expect(screen.getByText("满足登录条件后可能生效的权限")).toBeInTheDocument();
  expect(screen.getByText(/登录条件尚未满足/)).toBeInTheDocument();
  expect(screen.getByText("本部门及下级")).toBeInTheDocument();
  expect(screen.getByText("指定人员")).toBeInTheDocument();
  expect(screen.queryByText("全部")).not.toBeInTheDocument();
});
