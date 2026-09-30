import { legacyCapabilities } from "../../test/fixtures";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { OrganizationPage } from "./OrganizationPage";

const { get, post, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: patch } }));
const ok = (data: unknown) => ({ data, response: new Response() });

beforeEach(() => {
  get.mockImplementation((path: string) => Promise.resolve(ok((path.endsWith("/departments") || path.endsWith("/department-options")) ? [] : [])));
  post.mockResolvedValue(ok({ organization_id: 1 }));
});

it("creates a department through the generated organization route", async () => {
  render(<AppProviders><OrganizationPage capabilities={{ ...legacyCapabilities, manage_organization: true }} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新建部门" }));
  fireEvent.change(screen.getByRole("textbox", { name: "部门名称" }), { target: { value: "财务部" } });
  await waitFor(() => expect(screen.getByRole("button", { name: /^保\s*存$/ })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: /^保\s*存$/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/organization/departments", { body: { organization_name: "财务部", parent_id: null, status: "ACTIVE" } }));
});

it("shows all positions independently of the department tab and supports explicit department filtering", async () => {
  window.history.replaceState(null, "", "/organization?department=9");
  try {
    get.mockImplementation((path: string) => Promise.resolve(ok((path.endsWith("/departments") || path.endsWith("/department-options")) ? [
      { id: 9, name: "研发部", organization_id: 9, organization_code: "D9", organization_name: "研发部", parent_id: null, status: "ACTIVE" },
      { id: 10, name: "销售部", organization_id: 10, organization_code: "D10", organization_name: "销售部", parent_id: null, status: "ACTIVE" },
    ] : [
      { position_id: 1, position_code: "P1", position_name: "工程师", organization_id: 9, status: "ACTIVE" },
      { position_id: 2, position_code: "P2", position_name: "销售", organization_id: 10, status: "ACTIVE" },
    ])));
    render(<AppProviders><OrganizationPage capabilities={{ ...legacyCapabilities, manage_organization: true }} /></AppProviders>);
    expect((await screen.findAllByText("启用"))[0].closest(".erp-value-tag")).not.toBeNull();
    fireEvent.click(await screen.findByRole("tab", { name: "职位" }));
    expect(screen.getByText("工程师")).toBeInTheDocument();
    expect(screen.getByText("销售")).toBeInTheDocument();
    fireEvent.mouseDown(screen.getByRole("combobox", { name: "筛选所属部门" }));
    fireEvent.click(document.querySelector('.ant-select-item-option[title="研发部"]')!);
    await waitFor(() => expect(screen.queryByText("销售")).not.toBeInTheDocument());
    expect(screen.getByText("工程师")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^重\s*置$/ }));
    expect(screen.getByText("销售")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "新建职位" }));
    await waitFor(() => expect(screen.getByRole("combobox", { name: "所属部门" }).closest(".ant-select")).toHaveTextContent("研发部"));
  } finally {
    window.history.replaceState(null, "", "/");
  }
});
