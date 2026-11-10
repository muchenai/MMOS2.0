import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { ProjectCustomerInformation } from "./ProjectCustomerInformation";
import { customerContactsApi } from "./customerContactsApi";
import { customerCompaniesApi } from "./customerCompaniesApi";

const information = { project_id: 5, company_id: 12, company_snapshot: { short_name: "原主体", full_name: "原公司全称" }, project_version: 6, version: 2, can_change_company: true, can_edit: false, customer_type: null, customer_poc_ids: [], customer_pm_ids: [], resource_bp_ids: [], customer_poc: [], customer_pm: [], resource_bp: [] };
beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(customerContactsApi, "information").mockResolvedValue(information);
  vi.spyOn(customerCompaniesApi, "project").mockResolvedValue(information);
  vi.spyOn(customerCompaniesApi, "options").mockResolvedValue({ count: 1, items: [{ company_id: 13, company_code: "ZT13", customer_id: 7, customer_name: "字节", customer_code: "KH7", short_name: "新主体", full_name: "新公司全称", status: "ACTIVE" }] });
});
it("corrects only company and reason with the current project version and keeps failed edits", async () => {
  const save = vi.spyOn(customerCompaniesApi, "correctProject").mockRejectedValueOnce(new Error("验收 #18 尚未作废"));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectCustomerInformation projectId={5} customerId={7} /></ConfigProvider></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "补填或更正公司主体" }));
  expect(screen.queryByRole("button", { name: "配置项目客户信息" })).not.toBeInTheDocument();
  fireEvent.mouseDown(await screen.findByRole("combobox", { name: "目标公司主体" }));
  fireEvent.click(await screen.findByText("新主体 · 新公司全称"));
  fireEvent.change(screen.getByLabelText("更正依据"), { target: { value: "合同确认主体" } });
  fireEvent.click(screen.getByRole("button", { name: "保存公司主体" }));
  await waitFor(() => expect(save).toHaveBeenCalledWith(5, { company_id: 13, version: 6, reason: "合同确认主体" }));
  await waitFor(() => expect(screen.getByText("验收 #18 尚未作废")).toBeVisible());
  expect(screen.getByLabelText("更正依据")).toHaveValue("合同确认主体");
});
