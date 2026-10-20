import { render, screen } from "@testing-library/react";
import { Form } from "antd";
import { expect, it } from "vitest";
import { ApplicationBusinessFields } from "./ApplicationBusinessFields";
import { SubprojectInheritance } from "./SubprojectInheritance";
import { SubmissionDetails } from "../todos/SubmissionDetails";
import { options, type Schema } from "./api";

const people: Schema["ProjectRolePerson"][] = [
  { id: 11, name: "同名人员", employee_no: "E011", status: "ACTIVE", employment_status: "EMPLOYED" },
  { id: 12, name: "同名人员", employee_no: "E012", status: "ACTIVE", employment_status: "EMPLOYED" },
];
const snapshot = { pa_ids: [11, 12], pa_people: people, pa_name: "同名人员、同名人员", qa_lead_ids: [12], qa_lead_people: [people[1]], qa_lead_name: "同名人员" };

it("shows every array-only inherited identity in the parent preview without legacy role text", () => {
  render(<SubprojectInheritance snapshot={snapshot} />);
  expect(screen.getByText("同名人员 · E011、同名人员 · E012")).toBeVisible();
  expect(screen.getByText("同名人员 · E012")).toBeVisible();
});

it("shows array-only identities in a read-only application without legacy role text", () => {
  render(<Form><ApplicationBusinessFields snapshot={snapshot} editable={false} loadPeople={options} /></Form>);
  expect(screen.getByDisplayValue("同名人员 · E011、同名人员 · E012")).toBeVisible();
  expect(screen.getByDisplayValue("同名人员 · E012")).toBeVisible();
});

it("includes both array-only role facts in the frozen approval details", () => {
  render(<SubmissionDetails snapshot={snapshot} quotation={false} />);
  expect(screen.getByText("PA")).toBeVisible();
  expect(screen.getByText("QA 负责人")).toBeVisible();
  expect(screen.getByText("同名人员 · E011、同名人员 · E012")).toBeVisible();
  expect(screen.getByText("同名人员 · E012")).toBeVisible();
});

it("keeps historical role text readable when there is no identity to resolve", () => {
  render(<SubmissionDetails snapshot={{ pa_ids: [], pa: "历史PA文本", qa_lead_ids: [], qa_lead_name: "历史QA文本" }} quotation={false} />);
  expect(screen.getByText("历史PA文本")).toBeVisible();
  expect(screen.getByText("历史QA文本")).toBeVisible();
});

it("does not resurrect inherited names after the role was explicitly cleared", () => {
  render(<SubmissionDetails snapshot={{ pa_ids: [], pa_people: [], pa: "", pa_name: "已清空旧PA", qa_lead_ids: [], qa_lead_people: [], qa_lead: "", qa_lead_name: "已清空旧QA" }} quotation={false} />);
  expect(screen.queryByText(/已清空旧/)).not.toBeInTheDocument();
  expect(screen.getAllByText("—")).toHaveLength(2);
});
