import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { projectFixture } from "../../test/fixtures";
import type { Project } from "./api";
import { projectDetailGroups } from "./detail/projectDetailGroups";
import { ProjectEdit } from "./ProjectForms";
import { ProjectHistory } from "./ProjectHistory";
import { SubmissionDetails } from "../todos/SubmissionDetails";

const { patch } = vi.hoisted(() => ({ patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: vi.fn(async () => ({ data: { count: 0, items: [] }, response: new Response() })), PATCH: patch },
}));
beforeEach(() => {
  vi.resetAllMocks();
  patch.mockResolvedValue({ data: projectFixture, response: new Response() });
});

// L1: PMO basics are validated on save, and the shared fixture's free-text level is not an option.
const piecework: Project = { ...projectFixture, status: "WAITING_START", confidentiality_level: "L1", quoted_efficiency: "15.500000", quoted_efficiency_visible: true };
const pmoFields = ["project_name", "business_type", "confidentiality_level", "started_on", "ended_on", "terminal", "project_tag", "risk_level", "quoted_efficiency"];
const basics = (project: Project) => projectDetailGroups(project, vi.fn()).find(group => group.title === "基本信息")!.fields;
const edit = (project: Project) => render(<ProjectEdit project={project} onSaved={() => {}} onDenied={() => {}} onCancel={() => {}} />);

it("REQ-0039 F03: project details show the current value without the finance gate", () => {
  const field = basics({ ...piecework, can_view_finance: false }).find(item => item.label === "报价人效");
  expect(field).toBeDefined();
  render(<>{field!.value}</>);
  expect(screen.getByText("15.5 件/人/小时")).toBeInTheDocument();
});

it("REQ-0039 F03: an empty value reads 未填写 and non-piecework projects hide the field", () => {
  const empty = basics({ ...piecework, quoted_efficiency: null }).find(item => item.label === "报价人效");
  render(<>{empty!.value}</>);
  expect(screen.getByText("未填写")).toBeInTheDocument();
  expect(basics({ ...piecework, quoted_efficiency: null, quoted_efficiency_visible: false }).some(item => item.label === "报价人效")).toBe(false);
});

it("REQ-0039 F04: PMO edits by value, so re-typing the stored number is not a change", async () => {
  edit({ ...piecework, editable_fields: pmoFields });
  const input = screen.getByLabelText("报价人效");
  expect(input).toHaveValue("15.5");
  const save = screen.getByRole("button", { name: "保存项目" });
  fireEvent.change(input, { target: { value: "15.50" } });
  expect(save).toBeDisabled();
  fireEvent.change(input, { target: { value: "20" } });
  expect(save).toBeEnabled();
  fireEvent.click(save);
  await waitFor(() => expect(patch).toHaveBeenCalled());
  expect(patch.mock.calls[0][1].body).toEqual({ quoted_efficiency: "20", version: piecework.version });
});

it("REQ-0039 F04: clearing sends null and invalid input is blocked", async () => {
  edit({ ...piecework, editable_fields: pmoFields });
  const input = screen.getByLabelText("报价人效");
  fireEvent.change(input, { target: { value: "15件" } });
  fireEvent.click(screen.getByRole("button", { name: "保存项目" }));
  expect(await screen.findByText("请输入大于 0 的数字，或留空。无需填写单位。")).toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();
  fireEvent.change(input, { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: "保存项目" }));
  await waitFor(() => expect(patch).toHaveBeenCalled());
  expect(patch.mock.calls[0][1].body).toEqual({ quoted_efficiency: null, version: piecework.version });
});

it("REQ-0039 F04: the responsible PM sees the value read-only; non-piecework projects show nothing", () => {
  const { unmount } = edit({ ...piecework, editable_fields: ["remarks", "management_document_url", "key_progress"] });
  const readOnly = screen.getByDisplayValue("15.5 件/人/小时");
  expect(readOnly).toHaveAttribute("readonly");
  unmount();
  edit({ ...piecework, quoted_efficiency: null, quoted_efficiency_visible: false, editable_fields: pmoFields });
  expect(screen.queryByLabelText("报价人效")).not.toBeInTheDocument();
  expect(screen.queryByDisplayValue(/件\/人\/小时/)).not.toBeInTheDocument();
});

it("REQ-0039 §6: the project log shows 报价人效 changes with an explicit 空", () => {
  render(<ProjectHistory history={{ project_origin: "NATIVE", application: null, statuses: [], operations: [
    { id: 1, actor_id: 1, actor_name: "PMO", action: "project.updated", created_at: "2026-12-28T00:00:00Z", reason: "",
      before: { quoted_efficiency: "20.000000", remarks: "" }, after: { quoted_efficiency: null, remarks: "" } },
  ] }} />);
  expect(screen.getByText(/报价人效：\s*20\s*→\s*空/)).toBeInTheDocument();
});

it("REQ-0039: old-flow quote reviewers see the submitted 报价人效", () => {
  render(<SubmissionDetails quotation snapshot={{ pricing_method: "计件", unit_price: "2.000000", quoted_efficiency: "15.000000" }} />);
  expect(screen.getByText("报价人效")).toBeInTheDocument();
  expect(screen.getByText("15 件/人/小时")).toBeInTheDocument();
});
