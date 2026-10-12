import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { OrganizationPage } from "./OrganizationPage";
import { EMPTY_CAPABILITIES } from "./permissions";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post }, AUTH_EXPIRED_EVENT: "erp:auth-expired" }));
const ok = (data: unknown) => ({ data, response: new Response() });

it("creates a fixed-company position without a department and shows company-root departments", async () => {
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/departments")) return ok([{ organization_id: 2, organization_code: "D", organization_name: "研发部", organization_type: "DEPARTMENT", company_id: 1, company_name: "重庆沐晨人工智能科技有限公司", parent_id: 1, status: "ACTIVE", version: 0 }]);
    if (path.endsWith("/positions")) return ok([]);
    if (path.endsWith("/department-options")) return ok([{ id: 1, name: "重庆沐晨人工智能科技有限公司", company_id: 1, kind: "COMPANY", version: 0 }]);
    return ok([]);
  });
  post.mockResolvedValue(ok({ position_id: 1 }));
  render(<AppProviders><OrganizationPage capabilities={{ ...EMPTY_CAPABILITIES, permissions_mode: "GRANULAR", operations: { "organization.view_departments": true, "organization.view_positions": true, "organization.create_position": true } }} /></AppProviders>);
  expect(await screen.findByRole("tree")).toHaveTextContent("研发部");
  fireEvent.click(screen.getByRole("button", { name: "新建职位" }));
  const dialog = screen.getByRole("dialog");
  expect(await within(dialog).findByText("重庆沐晨人工智能科技有限公司")).toBeInTheDocument();
  expect(within(dialog).queryByLabelText("所属部门")).not.toBeInTheDocument();
  fireEvent.change(within(dialog).getByLabelText("职位名称"), { target: { value: "工程师" } });
  fireEvent.click(within(dialog).getByRole("button", { name: /^保\s*存$/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/organization/positions", { body: { name: "工程师", company_id: 1, status: "ACTIVE" } }));
});
