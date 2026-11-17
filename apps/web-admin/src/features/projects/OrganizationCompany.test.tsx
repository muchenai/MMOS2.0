import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { OrganizationPage } from "./OrganizationPage";
import { EMPTY_CAPABILITIES } from "./permissions";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post }, AUTH_EXPIRED_EVENT: "erp:auth-expired" }));
const ok = (data: unknown) => ({ data, response: new Response() });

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
