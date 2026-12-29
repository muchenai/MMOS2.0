import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { OrganizationPage } from "./OrganizationPage";
import { EMPTY_CAPABILITIES } from "./permissions";

const { get, post, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: patch }, AUTH_EXPIRED_EVENT: "erp:auth-expired" }));
const ok = (data: unknown) => ({ data, response: new Response() });
const company = { id: 1, name: "重庆沐晨人工智能科技有限公司", code: "ORG-0001", status: "ACTIVE", version: 3 };
const companyCaps = (operations: Record<string, boolean>) => ({ ...EMPTY_CAPABILITIES, permissions_mode: "GRANULAR" as const, operations: { "organization.view_companies": true, ...operations } });
function serveCompanies(rows: unknown[]) {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/companies") ? rows : []));
}

beforeEach(() => { vi.clearAllMocks(); });

it("lets a company editor rename the company with the displayed version", async () => {
  serveCompanies([company]);
  patch.mockResolvedValue(ok({ ...company, name: "新公司名", version: 4 }));
  render(<AppProviders><OrganizationPage capabilities={companyCaps({ "organization.edit_company": true })} /></AppProviders>);
  expect(await screen.findByText("重庆沐晨人工智能科技有限公司")).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "公司" })).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByRole("button", { name: "停用公司" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "编辑公司资料" }));
  const dialog = within(await screen.findByRole("dialog", { name: "编辑公司资料" }));
  fireEvent.change(dialog.getByLabelText("公司名称"), { target: { value: " 新公司名 " } });
  fireEvent.click(dialog.getByRole("button", { name: /^保\s*存$/ }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith("/api/v1/organization/companies/{company_id}", { params: { path: { company_id: 1 } }, body: { name: "新公司名", expected_version: 3 } }));
});

it("refreshes company names in both departments and positions after a rename", async () => {
  let name = "旧公司名";
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/companies")) return ok([{ ...company, name }]);
    if (path.endsWith("/departments")) return ok([{ organization_id: 7, organization_name: "研发部", organization_code: "D1", company_name: name, company_id: 1, parent_id: 1, status: "ACTIVE" }]);
    if (path.endsWith("/positions")) return ok([{ position_id: 8, position_name: "工程师", position_code: "P1", company_name: name, department_id: 7, status: "ACTIVE" }]);
    return ok([]);
  });
  patch.mockImplementation(async () => {
    name = "新公司名";
    return ok({ ...company, name, version: 4 });
  });
  render(<AppProviders><OrganizationPage capabilities={companyCaps({
    "organization.edit_company": true, "organization.view_departments": true, "organization.view_positions": true,
  })} /></AppProviders>);
  expect(await screen.findByText("旧公司名")).toBeVisible();
  fireEvent.click(screen.getByRole("tab", { name: "公司" }));
  fireEvent.click(await screen.findByRole("button", { name: "编辑公司资料" }));
  const dialog = within(await screen.findByRole("dialog", { name: "编辑公司资料" }));
  fireEvent.change(dialog.getByLabelText("公司名称"), { target: { value: "新公司名" } });
  fireEvent.click(dialog.getByRole("button", { name: /^保\s*存$/ }));
  await screen.findByText("新公司名");
  for (const tab of ["部门", "职位"]) {
    fireEvent.click(screen.getByRole("tab", { name: tab }));
    expect(await screen.findByRole("tabpanel", { name: tab })).toHaveTextContent("新公司名");
  }
});

it("explains the stop preconditions before sending a company status change", async () => {
  serveCompanies([company]);
  patch.mockResolvedValue(ok({ ...company, status: "INACTIVE", version: 4 }));
  render(<AppProviders><OrganizationPage capabilities={companyCaps({ "organization.set_company_status": true })} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "停用公司" }));
  const dialog = within(await screen.findByRole("dialog", { name: "停用公司" }));
  expect(dialog.getByText(/停用前需要先停用公司下的全部部门和职位/)).toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();
  fireEvent.click(dialog.getByRole("button", { name: "确认停用" }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith("/api/v1/organization/companies/{company_id}", { params: { path: { company_id: 1 } }, body: { status: "INACTIVE", expected_version: 3 } }));
});

it("offers company initialization only to a creator when no company exists", async () => {
  serveCompanies([]);
  post.mockResolvedValue(ok(company));
  const view = render(<AppProviders><OrganizationPage capabilities={companyCaps({})} /></AppProviders>);
  expect(await screen.findByText("尚未初始化公司")).toBeInTheDocument();
  expect(screen.queryByText(/部门、职位和人员都归属/)).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "初始化公司" })).not.toBeInTheDocument();
  view.unmount();
  render(<AppProviders><OrganizationPage capabilities={companyCaps({ "organization.create_company": true })} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "初始化公司" }));
  const dialog = within(await screen.findByRole("dialog", { name: "初始化公司" }));
  fireEvent.change(dialog.getByLabelText("公司名称"), { target: { value: "重庆沐晨人工智能科技有限公司" } });
  fireEvent.click(dialog.getByRole("button", { name: /^保\s*存$/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/organization/companies", { body: { name: "重庆沐晨人工智能科技有限公司", status: "ACTIVE" } }));
});

it("shows no company tab without the company view permission", async () => {
  serveCompanies([company]);
  render(<AppProviders><OrganizationPage capabilities={{ ...EMPTY_CAPABILITIES, permissions_mode: "GRANULAR", operations: { "organization.view_departments": true, "organization.edit_company": true } }} /></AppProviders>);
  expect(await screen.findByRole("tab", { name: "部门" })).toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "公司" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => String(path).endsWith("/companies"))).toBe(false);
});

it("requires a department and validity when creating a position and shows company-root departments", async () => {
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/departments")) return ok([{ organization_id: 2, organization_code: "D", organization_name: "研发部", organization_type: "DEPARTMENT", company_id: 1, company_name: "重庆沐晨人工智能科技有限公司", parent_id: 1, status: "ACTIVE", version: 0 }]);
    if (path.endsWith("/positions")) return ok([]);
    if (path.endsWith("/department-options")) return ok([{ id: 1, name: "重庆沐晨人工智能科技有限公司", company_id: 1, kind: "COMPANY", version: 0 }, { id: 2, name: "研发部", company_id: 1, kind: "DEPARTMENT", version: 0 }]);
    return ok([]);
  });
  post.mockResolvedValue(ok({ position_id: 1 }));
  render(<AppProviders><OrganizationPage capabilities={{ ...EMPTY_CAPABILITIES, permissions_mode: "GRANULAR", operations: { "organization.view_departments": true, "organization.view_positions": true, "organization.create_position": true } }} /></AppProviders>);
  expect(await screen.findByRole("tree")).toHaveTextContent("研发部");
  fireEvent.click(screen.getByRole("tab", { name: "职位" }));
  fireEvent.click(screen.getByRole("button", { name: "新建职位" }));
  const dialog = screen.getByRole("dialog");
  expect(await within(dialog).findByText("重庆沐晨人工智能科技有限公司")).toBeInTheDocument();
  expect(within(dialog).getByLabelText("所属部门")).toBeInTheDocument();
  fireEvent.mouseDown(within(dialog).getByRole('combobox', { name: '所属部门' }));
  fireEvent.click(await screen.findByText('研发部', { selector: '.ant-select-item-option-content' }));
  fireEvent.mouseDown(within(dialog).getByRole('combobox', { name: '有效性模式' }));
  fireEvent.click(await screen.findByText('永久启用', { selector: '.ant-select-item-option-content' }));
  fireEvent.change(within(dialog).getByLabelText("职位名称"), { target: { value: "工程师" } });
  fireEvent.click(within(dialog).getByRole("button", { name: /^保\s*存$/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/organization/structure/positions", { body: expect.objectContaining({ name: "工程师", company_id: 1, status: "ACTIVE", department_id: 2, validity_mode: "ALWAYS_ENABLED", idempotency_key: expect.any(String) }) }));
});
