import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { App } from "antd";
import { beforeEach, expect, it, vi } from "vitest";
import type { Schema } from "../api";
import { ProjectMemberPermissions } from "./ProjectMemberPermissions";
import { MemberFinancialSummary } from "./MemberFinancialSummary";

const { load, save, financial } = vi.hoisted(() => ({ load: vi.fn(), save: vi.fn(), financial: vi.fn() }));
vi.mock("../api", async original => {
  const actual = await original<typeof import("../api")>();
  return { ...actual, api: { ...actual.api, projectMemberPermissions: load, saveProjectMemberPermissions: save, projectMemberFinancialSummary: financial } };
});
const policy: Schema["ProjectMemberPermissionsOut"] = {
  version: 3, defaults: { PA: ["project_read", "weekly_read"], QA: ["project_read", "weekly_read"] },
  actions: [
    { key: "project_read", label: "项目资料", kind: "read", delegable: true, pa_allowed: true, qa_allowed: true },
    { key: "weekly_read", label: "查看周报", kind: "read", delegable: true, pa_allowed: true, qa_allowed: true },
    { key: "quote", label: "报价", kind: "amount", delegable: true, pa_allowed: true, qa_allowed: true },
    { key: "cost", label: "成本", kind: "amount", delegable: false, pa_allowed: true, qa_allowed: true },
    { key: "acceptance", label: "发起验收", kind: "write", delegable: true, pa_allowed: true, qa_allowed: false },
  ], members: [{ person_id: 48, name: "小林", roles: ["QA"], overrides: {}, effective: ["project_read", "weekly_read"], independent: [], blocked: [] }],
};
beforeEach(() => { vi.clearAllMocks(); load.mockResolvedValue(policy); save.mockResolvedValue({ ...policy, version: 4 }); });

it("can narrow QA reads and explicitly grant only one project amount to one member", async () => {
  render(<App><ProjectMemberPermissions projectId={19} pmId={4} /></App>);
  fireEvent.click(screen.getByRole("button", { name: "权限设置" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(await dialog.findByRole("checkbox", { name: "QA 报价" })).toBeDisabled();
  expect(dialog.getByRole("checkbox", { name: "PA 成本" })).toBeDisabled();
  fireEvent.click(dialog.getByRole("checkbox", { name: "QA 查看周报" }));
  fireEvent.click(dialog.getByText("成员权限"));
  expect(dialog.getByRole("combobox", { name: "小林 发起验收" })).toBeDisabled();
  expect(dialog.getByRole("row", { name: /发起验收/ })).toHaveTextContent("项目未授权");
  fireEvent.mouseDown(dialog.getByRole("combobox", { name: "小林 报价" }));
  fireEvent.click(await screen.findByText("单独开启", { selector: ".ant-select-item-option-content" }));
  expect(dialog.getByLabelText("影响成员")).toHaveTextContent("小林");
  expect(dialog.getByLabelText("影响成员")).toHaveTextContent("开启报价");
  fireEvent.click(dialog.getByRole("button", { name: /保\s*存/ }));
  await waitFor(() => expect(save).toHaveBeenCalledWith(19, {
    version: 3, defaults: { PA: ["project_read", "weekly_read"], QA: ["project_read"] },
    members: [{ person_id: 48, overrides: { quote: true } }],
  }));
});

it("displays only the amounts permitted in the selected project for the same QA", async () => {
  financial.mockImplementation(async (projectId: number) => ({
    quote_unit_price: projectId === 19 ? "10.60" : null, quote_pricing_method: "计件",
    invoiced_amount: null, received_amount: projectId === 21 ? "125" : null,
    invoice_status: "PARTIAL", receipt_status: "PARTIAL",
  }));
  const view = render(<MemberFinancialSummary key={19} projectId={19} actions={["project_read", "quote"]} />);
  expect(await screen.findByText("10.60")).toBeVisible();
  expect(screen.queryByText("累计开票")).not.toBeInTheDocument();
  expect(screen.queryByText("累计回款")).not.toBeInTheDocument();
  view.rerender(<MemberFinancialSummary key={21} projectId={21} actions={["project_read", "receipt"]} />);
  expect(await screen.findByText("累计回款")).toBeVisible();
  expect(screen.queryByText("报价单价")).not.toBeInTheDocument();
  expect(screen.queryByText("10.60")).not.toBeInTheDocument();
});
