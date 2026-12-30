import { ConfigProvider } from "antd";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { CustomerContacts, CustomerProjects } from "./CustomerContacts";
import { CustomerVisitLedger } from "./CustomerVisits";
import { ProjectCustomerInformation } from "./ProjectCustomerInformation";
import { customerContactsApi } from "./customerContactsApi";
import { customerCompaniesApi } from "./customerCompaniesApi";
import type { Schema } from "./api";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

const contact: Schema["CustomerContactOut"] = {
  id: 11,
  customer_id: 7,
  customer_name: "客户甲",
  name: "张联系人",
  version: 2,
  can_edit: false,
  can_view_visits: false,
  project_count: 2,
  project_roles: ["customer_poc", "customer_pm"],
  last_visit_date: null,
};
const capabilities: Schema["CustomerContactCapabilities"] = {
  can_view_all: true,
  can_manage: false,
  can_view_visits: false,
  can_manage_visits: false,
  can_manage_project_customers_all: false,
};
const information: Schema["ProjectCustomerInformation"] = {
  project_id: 5,
  project_version: 3,
  can_change_company: false,
  company_id: 12,
  company_snapshot: { company_id: 12, short_name: "主体甲", full_name: "主体甲有限公司" },
  version: 3,
  customer_type: "DIRECT",
  customer_poc_ids: [11, 12],
  customer_pm_ids: [11],
  resource_bp_ids: [],
  customer_poc: [
    { id: 11, name: "张联系人" },
    { id: 12, name: "李联系人" },
  ],
  customer_pm: [{ id: 11, name: "张联系人" }],
  resource_bp: [],
  can_edit: true,
};
const visit: Schema["CustomerVisitOut"] = {
  id: 4,
  contact_id: 11,
  visit_date: "2026-11-02",
  content: "确认交付范围",
  next_visit_ddl: "下周三前",
  open_issues: "补充验收材料",
  remarks: "客户提供附件",
  version: 1,
  actor_name: "增长同事",
  created_at: "2026-11-02T10:00:00Z",
  updated_at: "2026-11-02T10:00:00Z",
};
beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(customerContactsApi, "capabilities").mockResolvedValue(capabilities);
  vi.spyOn(customerContactsApi, "list").mockResolvedValue({
    count: 1,
    items: [contact],
  });
  vi.spyOn(customerContactsApi, "projects").mockResolvedValue({
    count: 0,
    items: [],
  });
  vi.spyOn(customerContactsApi, "visits").mockResolvedValue({
    count: 1,
    items: [visit],
  });
  vi.spyOn(customerContactsApi, "visitSummary").mockResolvedValue({
    last_visit_date: visit.visit_date,
  });
  vi.spyOn(customerContactsApi, "information").mockResolvedValue(information);
  vi.spyOn(customerContactsApi, "options").mockResolvedValue({
    count: 2,
    items: information.customer_poc,
  });
  vi.spyOn(customerCompaniesApi, "options").mockResolvedValue({ count: 1, items: [{ company_id: 12, company_code: "ZT12", customer_id: 7, customer_code: "KH7", customer_name: "客户甲", short_name: "主体甲", full_name: "主体甲有限公司", status: "ACTIVE" }] });
});
it("creates contact with explicit company identity rather than business customer identity", async () => {
  vi.mocked(customerContactsApi.capabilities).mockResolvedValue({ ...capabilities, can_manage: true });
  vi.spyOn(customerContactsApi, "customerOptions").mockResolvedValue({ count: 1, items: [{ id: 7, label: "客户甲" }] });
  const create = vi.spyOn(customerContactsApi, "create").mockResolvedValue(contact);
  render(<AppProviders><CustomerContacts customerId={7} customerName="客户甲" /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新增联系人" }));
  fireEvent.change(screen.getByLabelText("姓名"), { target: { value: "新联系人" } });
  fireEvent.click(screen.getByRole("button", { name: "保存联系人" }));
  expect(create).not.toHaveBeenCalled();
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "所属公司主体" }));
  fireEvent.click(await screen.findByText("主体甲 · 主体甲有限公司"));
  fireEvent.click(screen.getByRole("button", { name: "保存联系人" }));
  await waitFor(() => expect(create).toHaveBeenCalledWith({ company_id: 12, name: "新联系人", idempotency_key: expect.any(String) }));
});
it("creates a visit using only the selected company's minimal contact options", async () => {
  const load = vi.spyOn(customerContactsApi, "visitLedger").mockResolvedValue({ count: 0, items: [] });
  const options = vi.spyOn(customerContactsApi, "visitContacts").mockResolvedValue({
    count: 1, items: [{ id: 11, name: "张联系人" }],
  });
  const create = vi.spyOn(customerContactsApi, "createVisit").mockResolvedValue(visit);
  render(<AppProviders><CustomerVisitLedger customerId={7} canManage /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新增拜访" }));
  expect(options).not.toHaveBeenCalled();
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "所属公司主体" }));
  fireEvent.click(await screen.findByText("主体甲 · 主体甲有限公司"));
  await waitFor(() => expect(options).toHaveBeenCalledWith(7, 12,
    { offset: 0, limit: 20, search: "" }, expect.any(AbortSignal)));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "联系人" }));
  fireEvent.click(await screen.findByText("张联系人"));
  const date = screen.getByLabelText("实际拜访日期");
  fireEvent.mouseDown(date);
  fireEvent.change(date, { target: { value: visit.visit_date } });
  fireEvent.keyDown(date, { key: "Enter" });
  fireEvent.change(screen.getByLabelText("拜访内容"), { target: { value: visit.content } });
  fireEvent.click(screen.getByRole("button", { name: "保存拜访" }));
  await waitFor(() => expect(create).toHaveBeenCalledWith(11, {
    visit_date: visit.visit_date, content: visit.content, open_issues: "", next_visit_ddl: "", remarks: "",
    idempotency_key: expect.any(String),
  }, { customer_id: 7, company_id: 12 }));
  await waitFor(() => expect(load).toHaveBeenCalledTimes(2));
  expect(customerContactsApi.list).not.toHaveBeenCalled();
  expect(customerContactsApi.options).not.toHaveBeenCalled();
  expect(customerContactsApi.visitSummary).not.toHaveBeenCalled();
});
it("does not request visit data or show editing controls to contact readers", async () => {
  render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CustomerContacts customerId={7} customerName="客户甲" />
      </ConfigProvider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "张联系人" }));
  await waitFor(() =>
    expect(screen.getByRole("tab", { name: "关联项目" })).toBeVisible(),
  );
  expect(
    screen.queryByRole("tab", { name: "拜访记录" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "新增联系人" }),
  ).not.toBeInTheDocument();
  expect(customerContactsApi.visits).not.toHaveBeenCalled();
  expect(customerContactsApi.visitSummary).not.toHaveBeenCalled();
  expect(screen.queryByText("最近拜访日期", { exact: true })).not.toBeInTheDocument();
});
it("loads protected visit summary and records only after the authorized tab is opened", async () => {
  vi.mocked(customerContactsApi.capabilities).mockResolvedValue({
    ...capabilities,
    can_manage: true,
    can_view_visits: true,
    can_manage_visits: true,
  });
  vi.mocked(customerContactsApi.list).mockResolvedValue({
    count: 1,
    items: [{ ...contact, can_edit: true, can_view_visits: true }],
  });
  render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CustomerContacts customerId={7} customerName="客户甲" />
      </ConfigProvider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "张联系人" }));
  expect(customerContactsApi.visits).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("tab", { name: "拜访记录" }));
  await waitFor(() => expect(screen.getByText("确认交付范围")).toBeVisible());
  expect(screen.getByText("最近拜访日期 2026-11-02")).toBeVisible();
  expect(screen.getByRole("button", { name: "新增拜访" })).toBeVisible();
  expect(screen.getByText("下周三前")).toBeVisible();
  expect(screen.getByText("补充验收材料")).toBeVisible();
  expect(screen.getByText("客户提供附件")).toBeVisible();
  expect(screen.getByRole("button", { name: "更正记录" })).toBeVisible();
  expect(
    screen.queryByRole("button", { name: /删除|停用/ }),
  ).not.toBeInTheDocument();
});
it("shows project counts and role tags without per-contact project requests", async () => {
  render(<AppProviders><CustomerContacts customerId={7} customerName="客户甲" /></AppProviders>);
  expect(await screen.findByRole("columnheader", { name: "承担的项目角色" })).toBeVisible();
  expect(screen.getByText("客户POC")).toBeVisible();
  expect(screen.getByText("客户PM")).toBeVisible();
  expect(screen.getByRole("button", { name: "详情" })).toBeVisible();
  expect(customerContactsApi.projects).not.toHaveBeenCalled();
});
it("keeps the visit tab open while refreshing the contact list after a save", async () => {
  vi.mocked(customerContactsApi.capabilities).mockResolvedValue({
    ...capabilities, can_view_visits: true, can_manage_visits: true,
  });
  vi.mocked(customerContactsApi.list).mockResolvedValue({
    count: 1, items: [{ ...contact, can_view_visits: true }],
  });
  const save = vi.spyOn(customerContactsApi, "updateVisit").mockResolvedValue(visit);
  render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CustomerContacts customerId={7} customerName="客户甲" />
      </ConfigProvider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "张联系人" }));
  fireEvent.click(screen.getByRole("tab", { name: "拜访记录" }));
  fireEvent.click(await screen.findByRole("button", { name: "更正记录" }));
  fireEvent.change(screen.getByLabelText("拜访内容"), { target: { value: "补充交付范围" } });
  fireEvent.click(screen.getByRole("button", { name: "保存拜访" }));
  await waitFor(() => expect(save).toHaveBeenCalledOnce());
  await waitFor(() => expect(customerContactsApi.list).toHaveBeenCalledTimes(2));
  expect(screen.getByRole("tab", { name: "拜访记录" })).toHaveAttribute("aria-selected", "true");
  await waitFor(() => expect(screen.getByText("补充验收材料")).toBeVisible());
});
it("hides an open protected detail immediately when capabilities are revoked", async () => {
  vi.mocked(customerContactsApi.capabilities).mockResolvedValue({
    ...capabilities,
    can_view_visits: true,
  });
  vi.mocked(customerContactsApi.list).mockResolvedValue({
    count: 1,
    items: [{ ...contact, can_view_visits: true }],
  });
  render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CustomerContacts customerId={7} customerName="客户甲" />
      </ConfigProvider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "张联系人" }));
  fireEvent.click(screen.getByRole("tab", { name: "拜访记录" }));
  await waitFor(() => expect(screen.getByText("确认交付范围")).toBeVisible());
  vi.mocked(customerContactsApi.capabilities).mockResolvedValue(capabilities);
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() =>
    expect(screen.queryByText("确认交付范围")).not.toBeInTheDocument(),
  );
});
it("saves optional customer roles through the dedicated versioned endpoint", async () => {
  const save = vi
    .spyOn(customerContactsApi, "saveInformation")
    .mockResolvedValue(information);
  render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <ProjectCustomerInformation projectId={5} customerId={7} />
      </ConfigProvider>
    </AppProviders>,
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "配置项目客户信息" }),
  );
  expect(screen.getAllByText("张联系人").length).toBeGreaterThan(1);
  fireEvent.click(screen.getByRole("button", { name: "保存客户信息" }));
  await waitFor(() =>
    expect(save).toHaveBeenCalledWith(5, {
      version: 3,
      customer_type: "DIRECT",
      customer_poc_ids: [11, 12],
      customer_pm_ids: [11],
      resource_bp_ids: [],
    }),
  );
  expect(customerContactsApi.options).toHaveBeenCalledWith(
    7,
    expect.objectContaining({ project_id: 5 }),
    expect.any(AbortSignal),
  );
});
it("offers a thin project list without requesting a full project", async () => {
  vi.spyOn(customerContactsApi, "customerProjects").mockResolvedValue({
    count: 1,
    items: [{ ...information, can_view_information: true, project_code: "PR5", project_name: "客户项目" }],
  });
  render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <CustomerProjects customerId={7} />
      </ConfigProvider>
    </AppProviders>,
  );
  expect(await screen.findByText("客户项目")).toBeVisible();
  expect(screen.getByText("张联系人、李联系人")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "查看项目客户信息" }));
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "配置项目客户信息" }),
    ).toBeVisible(),
  );
});


it("carries the current company when creating a contact from subject detail", async () => {
  vi.spyOn(customerContactsApi, "capabilities").mockResolvedValue({ ...capabilities, can_manage: true });
  vi.spyOn(customerContactsApi, "list").mockResolvedValue({ count: 0, items: [] });
  vi.spyOn(customerCompaniesApi, "options").mockResolvedValue({ count: 1, items: [{ company_id: 12, customer_id: 7, company_code: "ZT12", customer_code: "KH7", customer_name: "客户甲", short_name: "主体甲", full_name: "主体甲有限公司", status: "ACTIVE" }] });
  const create = vi.spyOn(customerContactsApi, "create").mockResolvedValue(contact);
  render(<AppProviders><CustomerContacts customerId={7} customerName="客户甲" companyId={12} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新增联系人" }));
  fireEvent.change(screen.getByLabelText("姓名"), { target: { value: "新联系人" } });
  fireEvent.click(screen.getByRole("button", { name: "保存联系人" }));
  await waitFor(() => expect(create).toHaveBeenCalledWith(expect.objectContaining({ company_id: 12, name: "新联系人" })));
});

it("provides an explicit cancel button in the contact editor modal", async () => {
  vi.spyOn(customerContactsApi, "capabilities").mockResolvedValue({ ...capabilities, can_manage: true });
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><CustomerContacts customerId={7} customerName="客户甲" companyId={12} /></ConfigProvider></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新增联系人" }));
  const dialog = await screen.findByRole("dialog");
  fireEvent.click(screen.getByRole("button", { name: /^取\s*消$/ }));
  await waitFor(() => expect(dialog).not.toBeInTheDocument());
});
