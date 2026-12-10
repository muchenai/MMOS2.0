import { ConfigProvider } from "antd";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { legacyCapabilities as baseCapabilities } from "../../test/fixtures";
import { fullFinanceAccess, withFinanceFields } from "../../test/financeFixtures";
import { clearAllPersistedPageStates } from "../../shared/navigation/pageStateStore";
import { CustomerContacts } from "./CustomerContacts";
import { CustomerVisits } from "./CustomerVisits";
import { MasterDataPage } from "./MasterDataPage";
import { ProjectCompanyEditor } from "./ProjectCompanyEditor";
import { ProjectCustomerInformation } from "./ProjectCustomerInformation";

const { get, post, patch, remove } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  remove: vi.fn(),
}));

vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get, POST: post, PATCH: patch, DELETE: remove },
}));

const fullCaps = {
  ...baseCapabilities,
  finance_fields: { customer: fullFinanceAccess("customer") },
};

beforeEach(() => {
  get.mockReset();
  post.mockReset();
  patch.mockReset();
  remove.mockReset();
  clearAllPersistedPageStates();
  window.history.replaceState(null, "", "/");
});

describe("Batch B & C customer management defect regressions", () => {
  it("BUG-CUST-001 & BUG-CUST-002: hides empty toolbar for read-only users and keeps compact table scroll width", async () => {
    get.mockResolvedValue({
      data: withFinanceFields(
        {
          count: 1,
          items: [{ customer_id: 7, customer_code: "KH7", customer_name: "只读客户", project_prefix: "ZD", status: "ACTIVE", version: 1 }],
        },
        "customer",
      ),
      response: new Response(),
    });
    const readOnlyCaps = {
      ...fullCaps,
      permissions_mode: "GRANULAR" as const,
      manage_customers: false,
      operations: { "annotation.view_customers": true, "iam.access_finance": true },
    };
    const { container } = render(
      <AppProviders>
        <MasterDataPage kind="customers" capabilities={readOnlyCaps} />
      </AppProviders>,
    );
    expect(await screen.findByText("只读客户")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "新建客户" })).not.toBeInTheDocument();
    expect(container.querySelector(".erp-scroll-list-toolbar")).not.toBeInTheDocument();
    const tableEl = container.querySelector("table");
    expect(tableEl?.style.minWidth).not.toBe("1500px");
  });

  it("BUG-CUST-004: skips empty PATCH when editing customer with no field changes", async () => {
    get.mockResolvedValue({
      data: withFinanceFields(
        {
          count: 1,
          items: [{ customer_id: 7, customer_code: "KH7", customer_name: "星海客户", project_prefix: "XH", status: "ACTIVE", version: 1 }],
        },
        "customer",
      ),
      response: new Response(),
    });
    render(
      <AppProviders>
        <MasterDataPage kind="customers" capabilities={{ ...fullCaps, manage_customers: true }} />
      </AppProviders>,
    );
    await screen.findByText("星海客户");
    fireEvent.click(screen.getByRole("button", { name: "管理客户" }));
    const dialog = await screen.findByRole("dialog", { name: "管理客户" });
    fireEvent.click(within(dialog).getByRole("button", { name: /保\s*存/ }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "管理客户" })).not.toBeInTheDocument());
    expect(patch).not.toHaveBeenCalled();
  });

  it("BUG-CUST-005: validates project_prefix with a single error message and maxLength=16", async () => {
    get.mockResolvedValue({
      data: withFinanceFields({ count: 0, items: [] }, "customer"),
      response: new Response(),
    });
    render(
      <AppProviders>
        <MasterDataPage kind="customers" capabilities={{ ...fullCaps, manage_customers: true }} />
      </AppProviders>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "新建客户" }));
    const dialog = await screen.findByRole("dialog", { name: "新建客户" });
    const nameInput = within(dialog).getByLabelText("客户名称");
    const prefixInput = within(dialog).getByLabelText("项目编号前缀");
    expect(prefixInput).toHaveAttribute("maxlength", "16");
    fireEvent.change(nameInput, { target: { value: "新客户" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /保\s*存/ }));
    await waitFor(() => expect(dialog.querySelectorAll(".ant-form-item-explain-error")).toHaveLength(1));
    expect(post).not.toHaveBeenCalled();
  });

  it("BUG-CUST-006: keeps customer search input mounted and focused while loading search results", async () => {
    let releaseSearch!: (value: unknown) => void;
    const pendingSearch = new Promise((resolve) => {
      releaseSearch = resolve;
    });
    get
      .mockResolvedValueOnce({
        data: withFinanceFields(
          { count: 1, items: [{ customer_id: 7, customer_code: "KH7", customer_name: "初始客户", project_prefix: "CS", status: "ACTIVE", version: 1 }] },
          "customer",
        ),
        response: new Response(),
      })
      .mockImplementationOnce(() => pendingSearch);

    render(
      <AppProviders>
        <MasterDataPage kind="customers" capabilities={{ ...fullCaps, manage_customers: true }} />
      </AppProviders>,
    );
    await screen.findByText("初始客户");
    const searchInput = screen.getByRole("searchbox", { name: "搜索客户" });
    searchInput.focus();
    fireEvent.change(searchInput, { target: { value: "星海智能" } });
    fireEvent.keyDown(searchInput, { key: "Enter" });
    // Search input stays mounted & focused while second request is still in-flight
    expect(screen.getByRole("searchbox", { name: "搜索客户" })).toBe(searchInput);
    expect(searchInput).toHaveFocus();
    releaseSearch({
      data: withFinanceFields({ count: 0, items: [] }, "customer"),
      response: new Response(),
    });
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  });

  it("BUG-CUST-007: uses required placeholder without (选填) when creating a customer contact", async () => {
    get.mockImplementation(async (path: string) => {
      if (path.endsWith("/customer-contacts/capabilities")) {
        return {
          data: {
            can_view: true,
            can_manage: true,
            can_view_visits: false,
            can_manage_visits: false,
            can_view_projects: false,
            can_manage_projects: false,
          },
          response: new Response(),
        };
      }
      if (path.includes("/contacts")) return { data: { count: 0, items: [] }, response: new Response() };
      return { data: { count: 0, items: [] }, response: new Response() };
    });

    render(
      <AppProviders>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <CustomerContacts customerId={7} customerName="测试客户" />
        </ConfigProvider>
      </AppProviders>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "新增联系人" }));
    expect(await screen.findByText("搜索并选择所属公司主体")).toBeInTheDocument();
    expect(screen.queryByText(/（选填）/)).not.toBeInTheDocument();
  });

  it("BUG-CUST-008: provides Cancel buttons in project customer/company modals and blocks future visit dates + trims remarks", async () => {
    const cancelCompany = vi.fn();
    get.mockImplementation(async (path: string) => {
      if (path.includes("/company")) {
        return {
          data: {
            project_id: 12,
            project_version: 2,
            customer_id: 7,
            company_id: 3,
            company_snapshot: { company_id: 3, company_code: "ZT000003", short_name: "主体简称", full_name: "主体全称" },
            can_change_company: true,
          },
          response: new Response(),
        };
      }
      if (path.includes("/customer-information")) {
        return {
          data: {
            project_id: 12,
            customer_id: 7,
            customer_name: "测试客户",
            company_id: 3,
            company_snapshot: { company_id: 3, company_code: "ZT000003", short_name: "主体简称", full_name: "主体全称" },
            customer_type: "KA",
            version: 1,
            can_edit: true,
            can_change_company: false,
            customer_poc_ids: [],
            customer_pm_ids: [],
            resource_bp_ids: [],
            customer_poc: [],
            customer_pm: [],
            resource_bp: [],
          },
          response: new Response(),
        };
      }
      if (path.includes("/visits/summary")) {
        return { data: { last_visit_date: null }, response: new Response() };
      }
      if (path.includes("/visits")) {
        return { data: { count: 0, items: [] }, response: new Response() };
      }
      return { data: { count: 0, items: [] }, response: new Response() };
    });

    const companyView = render(
      <AppProviders>
        <ProjectCompanyEditor projectId={12} customerId={7} onSaved={vi.fn()} onCancel={cancelCompany} onDenied={vi.fn()} />
      </AppProviders>,
    );
    fireEvent.click(await screen.findByRole("button", { name: /取\s*消/ }));
    expect(cancelCompany).toHaveBeenCalledTimes(1);
    companyView.unmount();

    const profileView = render(
      <AppProviders>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <ProjectCustomerInformation projectId={12} customerId={7} />
        </ConfigProvider>
      </AppProviders>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "配置项目客户信息" }));
    const profileDialog = await screen.findByRole("dialog", { name: "配置项目客户信息" });
    fireEvent.click(within(profileDialog).getByRole("button", { name: /取\s*消/ }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "保存客户信息" })).not.toBeInTheDocument());
    profileView.unmount();

    post.mockResolvedValue({ data: { id: 99, version: 1 }, response: new Response() });
    render(
      <AppProviders>
        <CustomerVisits contactId={5} canManage />
      </AppProviders>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "新增拜访" }));
    const visitDialog = await screen.findByRole("dialog", { name: "新增拜访" });
    const dateInput = within(visitDialog).getByLabelText("实际拜访日期");
    const contentInput = within(visitDialog).getByLabelText("拜访内容");
    const remarksInput = within(visitDialog).getByLabelText("拜访备注");

    // Future date is rejected by DateInput disabledDate and cannot be submitted
    fireEvent.mouseDown(dateInput);
    fireEvent.change(dateInput, { target: { value: "2099-01-01" } });
    fireEvent.keyDown(dateInput, { key: "Enter" });
    fireEvent.change(contentInput, { target: { value: "  沟通续签进度  " } });
    fireEvent.change(remarksInput, { target: { value: "    " } });
    fireEvent.click(within(visitDialog).getByRole("button", { name: /保\s*存/ }));
    await waitFor(() => expect(visitDialog.querySelectorAll(".ant-form-item-explain-error").length).toBeGreaterThanOrEqual(1));
    expect(post).not.toHaveBeenCalled();

    // Valid past/today date submits trimmed content and trimmed blank remarks
    fireEvent.mouseDown(dateInput);
    fireEvent.change(dateInput, { target: { value: "2026-10-08" } });
    fireEvent.keyDown(dateInput, { key: "Enter" });
    fireEvent.click(within(visitDialog).getByRole("button", { name: /保\s*存/ }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        "/api/v1/annotation-projects/customer-contacts/{contact_id}/visits",
        expect.objectContaining({
          body: expect.objectContaining({
            visit_date: "2026-10-08",
            content: "沟通续签进度",
            remarks: "",
          }),
        }),
      ),
    );
  });
});
