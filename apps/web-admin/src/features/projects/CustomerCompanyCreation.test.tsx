import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { legacyCapabilities } from "../../test/fixtures";
import { fullFinanceAccess } from "../../test/financeFixtures";
import { MasterDataPage } from "./MasterDataPage";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));

beforeEach(() => {
  vi.resetAllMocks();
  window.history.replaceState(null, "", "/finance/customers");
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  post.mockResolvedValue({ data: { customer_id: 3, customer_code: "KH000003", customer_name: "统一客户" }, response: new Response() });
});

it("creates the unified customer with a mandatory immutable prefix and leaves company billing data to its own editor", async () => {
  render(<AppProviders><MasterDataPage kind="customers" capabilities={{ ...legacyCapabilities, manage_customers: true, finance_fields: { customer: fullFinanceAccess("customer") } }} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新建客户" }));
  fireEvent.change(screen.getByLabelText("客户名称"), { target: { value: "统一客户" } });
  fireEvent.change(screen.getByLabelText("项目编号前缀"), { target: { value: " mc " } });
  expect(screen.queryByLabelText("纳税人识别号")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("客户全名")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("状态")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "保存客户" }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  const body = post.mock.calls[0][1].body;
  expect(body.customer_name).toBe("统一客户");
  expect(body.project_prefix).toBe("MC");
  expect(body).not.toHaveProperty("taxpayer_id");
  expect(body).not.toHaveProperty("customer_full_name");
});

it("blocks creation when the prefix is missing or invalid", async () => {
  render(<AppProviders><MasterDataPage kind="customers" capabilities={{ ...legacyCapabilities, manage_customers: true, finance_fields: { customer: { ...fullFinanceAccess("customer"), project_prefix: { read: "full", editable: false, exportable: false } } } }} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新建客户" }));
  fireEvent.change(screen.getByLabelText("客户名称"), { target: { value: "必填客户" } });
  fireEvent.click(screen.getByRole("button", { name: "保存客户" }));
  await waitFor(() => expect(screen.getByText("请填写项目编号前缀")).toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("项目编号前缀"), { target: { value: "MC-1" } });
  fireEvent.click(screen.getByRole("button", { name: "保存客户" }));
  await waitFor(() => expect(screen.getByText("前缀须为1至16位英文字母或数字")).toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});
