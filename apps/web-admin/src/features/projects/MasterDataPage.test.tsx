import { readFileSync } from "node:fs";
import { legacyCapabilities as baseCapabilities } from "../../test/fixtures";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { clearAllPersistedPageStates } from "../../shared/navigation/pageStateStore";
import { MasterDataPage } from "./MasterDataPage";
import { HistoricalPersonImport } from "../hr/HistoricalPersonImport";

import { fullFinanceAccess } from "../../test/financeFixtures";
const legacyCapabilities = { ...baseCapabilities, finance_fields: { customer: fullFinanceAccess("customer") } };

const { get, post, patch, remove } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn(), remove: vi.fn() }));
vi.mock("../../shared/api/client", async () => {
  const { withFinanceFields } = await import("../../test/financeFixtures");
  return { erpApi: { GET: async (...args: unknown[]) => {
    const response = await get(...args);
    return response?.data && String(args[0]).includes("customers") ? { ...response, data: withFinanceFields(response.data, "customer") } : response;
  }, POST: post, PATCH: patch, DELETE: remove } };
});

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  clearAllPersistedPageStates();
  remove.mockReset();
});

it("opens customer details from the name and keyboard while keeping management actions separate", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ customer_id: 7, customer_code: "KH7", customer_name: "详情客户", status: "ACTIVE" }] }, response: new Response() });
  const navigate = vi.fn();
  render(<AppProviders><MasterDataPage kind="customers" capabilities={{ ...legacyCapabilities, manage_customers: true }} navigate={navigate} /></AppProviders>);
  const link = await screen.findByRole("link", { name: "详情客户" });
  expect(link).toHaveAttribute("href", "/finance/customers/7");
  fireEvent.click(link);
  fireEvent.keyDown(link.closest("tr")!, { key: "Enter" });
  expect(navigate).toHaveBeenCalledTimes(2);
  expect(navigate).toHaveBeenLastCalledWith("/finance/customers/7");
  fireEvent.click(screen.getByRole("button", { name: "管理客户" }));
  expect(await screen.findByRole("dialog", { name: "管理客户" })).toBeInTheDocument();
  expect(navigate).toHaveBeenCalledTimes(2);
});

it("keeps company billing fields out of the unified customer list", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ customer_id: 7, customer_code: "KH7", customer_name: "客户甲", customer_full_name: "历史有限公司", taxpayer_id: "历史税号", project_prefix: "C0007", status: "ACTIVE" }] }, response: new Response() });
  render(<AppProviders><MasterDataPage kind="customers" capabilities={{ ...legacyCapabilities, manage_customers: true }} /></AppProviders>);
  await screen.findByText("客户甲");
  for (const label of ["客户全名", "纳税人识别号", "账期", "历史税号"]) expect(screen.queryByText(label)).not.toBeInTheDocument();
  // Customers are identified by code and name; the internal database id is not a user-facing column.
  expect(screen.queryByRole("columnheader", { name: "客户 ID" })).not.toBeInTheDocument();
  expect(screen.getByRole("columnheader", { name: "客户名称" })).toBeInTheDocument();
});

it("opens personnel creation in a dialog", async () => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  render(<AppProviders><MasterDataPage kind="people" capabilities={{ ...legacyCapabilities, manage_people: true }} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新建人员" }));
  expect(screen.getByRole("dialog", { name: "新建人员" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "删除客户" })).not.toBeInTheDocument();
});

it("shows the current position in the personnel master", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ person_id: 8, employee_no: "E8", name: "张三", status: "ACTIVE", position_id: 2, position_name: "项目经理", employment_type: "FULL_TIME", hire_date: "2026-11-10", on_duty_days: 5, current_manager: { id: 9, name: "测试经理" }, current_work_location: { id: 3, name: "测试总部", code: "LOC3" } }] }, response: new Response() });
  render(<AppProviders><MasterDataPage kind="people" capabilities={{ ...legacyCapabilities, manage_people: true }} /></AppProviders>);
  expect(await screen.findByText("项目经理")).toBeInTheDocument();
  for (const value of ["全职", "2026-11-10", "5 天", "测试经理", "测试总部"]) expect(screen.getByText(value)).toBeInTheDocument();
  expect(screen.getByLabelText("人员主库")).toBeInTheDocument();
  expect(screen.queryByRole("columnheader", { name: "人员 ID" })).not.toBeInTheDocument();
  expect(screen.getByRole("columnheader", { name: "工号" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "编辑人员" }));
  expect(screen.getByRole("textbox", { name: "当前职位" })).toHaveValue("项目经理");
});

it('shows December labels and only flags eligible people as pending', async () => {
  const person = { name: '职能甲', status: 'ACTIVE', monthly_cost_label: { month: '2026-12-01', label: '', pending: false } };
  get.mockResolvedValue({ data: { count: 3, items: [
    { ...person, person_id: 1 }, { ...person, person_id: 2, name: '交付乙', monthly_cost_label: { ...person.monthly_cost_label, pending: true } },
    { ...person, person_id: 3, name: '交付丙', monthly_cost_label: { ...person.monthly_cost_label, label: 'L3' } },
  ] }, response: new Response() });
  render(<AppProviders><MasterDataPage kind="people" capabilities={{ ...legacyCapabilities, permissions_mode: 'GRANULAR', operations: { 'hr.view_people': true } }} /></AppProviders>);
  const personRow = (name: string) => within(screen.getByText(name).closest('tr')!);
  expect(await screen.findByRole('columnheader', { name: '人员成本级别' })).toBeVisible();
  expect(personRow('交付丙').getByText('L3')).toBeVisible();
  expect(personRow('交付乙').getByText('待补标签')).toBeVisible();
  expect(personRow('职能甲').queryByText('待补标签')).toBeNull();
});

it('opens person detail by row and keyboard and hides direct writes in granular mode', async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ person_id: 8, employee_no: 'E8', name: '合成员工', status: 'ACTIVE', current_company: { id: 1, name: '合成公司', code: 'C1' }, current_department: { id: 2, name: '合成部门', code: 'D2' }, current_position: { id: 3, name: '项目经理', code: 'P3' }, position_name: '项目经理' }] }, response: new Response() });
  const navigate = vi.fn();
  render(<AppProviders><MasterDataPage kind="people" navigate={navigate} capabilities={{ ...legacyCapabilities, permissions_mode: 'GRANULAR', operations: { 'hr.view_people': true, 'hr.edit_person': true, 'hr.create_person': true, 'hr.set_person_status': true } }} /></AppProviders>);
  const row = (await screen.findByText('合成员工')).closest('tr')!;
  fireEvent.keyDown(row, { key: 'Enter' });
  fireEvent.click(screen.getByText('合成部门'));
  expect(navigate).toHaveBeenCalledTimes(2);
  expect(navigate).toHaveBeenLastCalledWith('/people/8');
  for (const name of ['新建人员', '编辑人员', '启停人员']) {
    expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
  }
});

it('keeps legacy maintenance actions without advertising granular person detail', async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ person_id: 8, employee_no: 'E8', name: '合成员工', status: 'ACTIVE' }] }, response: new Response() });
  const navigate = vi.fn();
  render(<AppProviders><MasterDataPage kind="people" navigate={navigate} manageAssignments capabilities={{ ...legacyCapabilities, manage_people: true }} /></AppProviders>);
  const row = (await screen.findByText('合成员工')).closest('tr')!;
  expect(row).not.toHaveAttribute('tabindex');
  expect(row).not.toHaveClass('mmos-clickable-row');
  fireEvent.keyDown(row, { key: 'Enter' });
  fireEvent.click(screen.getByText('合成员工'));
  expect(navigate).not.toHaveBeenCalled();
  expect(screen.getByRole('button', { name: '编辑人员' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: '启停人员' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: '任职管理' })).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '编辑人员' }));
  expect(await screen.findByRole('dialog', { name: '编辑人员' })).toBeInTheDocument();
  expect(navigate).not.toHaveBeenCalled();
});

it.each([[null, "待确认"], ["LEAVING", "离职中"]] as const)(
  "shows read-only employment status %s",
  async (employment_status, label) => {
    get.mockResolvedValue({
      data: { count: 1, items: [{ person_id: 8, employee_no: "E8", name: "张三", status: "ACTIVE", position_name: "项目经理", employment_status }] },
      response: new Response(),
    });
    render(<AppProviders><MasterDataPage kind="people" capabilities={{ ...legacyCapabilities, manage_people: true }} /></AppProviders>);
    expect(await screen.findByText(label)).toBeInTheDocument();
    const headers = screen.getAllByRole("columnheader").map((node) => node.textContent);
    expect(headers.slice(-8)).toEqual(["公司职位", "工作地点", "直属经理", "入职日期", "在岗时长", "在职状态", "档案状态", "操作"]);
    fireEvent.click(screen.getByRole("button", { name: "编辑人员" }));
    expect(screen.getByRole("textbox", { name: "在职状态" })).toHaveValue(label);
    expect(screen.getByRole("textbox", { name: "在职状态" })).toBeDisabled();
  },
);

it("filters personnel from a difference link by employee number", async () => {
  window.history.replaceState(null, "", "/people?search=E%201");
  try {
    get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
    render(<AppProviders><MasterDataPage kind="people" capabilities={{ ...legacyCapabilities, manage_people: true }} /></AppProviders>);
    await waitFor(() => expect(get).toHaveBeenCalledWith(
      "/api/v1/hr/people",
      expect.objectContaining({ params: { query: { search: "E 1", offset: 0, limit: 20 } } }),
    ));
  } finally {
    window.history.replaceState(null, "", "/");
  }
});

it("creates a customer with a manual prefix and generated customer code", async () => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  post.mockResolvedValue({
    data: {
      customer_id: 1,
      customer_code: "KH000001",
      customer_name: "新客户",
      project_prefix: "C0001",
      status: "ACTIVE",
    },
    response: new Response(),
  });
  render(
    <AppProviders>
      <MasterDataPage kind="customers" capabilities={{ ...legacyCapabilities, manage_customers: true }} />
    </AppProviders>,
  );

  fireEvent.click(await screen.findByRole("button", { name: "新建客户" }));
  const dialog = screen.getByRole("dialog", { name: "新建客户" });
  expect(dialog).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "删除客户" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("checkbox", { name: "是否需要签单" }));
  expect(screen.queryByRole("textbox", { name: "客户编码" })).not.toBeInTheDocument();
  fireEvent.change(screen.getByRole("textbox", { name: "项目编号前缀" }), { target: { value: "MC" } });
  fireEvent.change(screen.getByRole("textbox", { name: "客户名称" }), {
    target: { value: "新客户" },
  });
  fireEvent.click(screen.getByRole("button", { name: "保存客户" }));

  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/customers",
      expect.objectContaining({ body: { idempotency_key: expect.any(String), customer_name: "新客户", project_prefix: "MC", requires_quotation_signing: true } }),
    ),
  );
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "新建客户" })).not.toBeInTheDocument());
});

it("manages a customer with disabled identifiers and updates only editable fields", async () => {
  get.mockResolvedValue({
    data: {
      count: 1,
      items: [{
        customer_id: 1,
        customer_code: "KH000001",
        customer_name: "原客户",
        customer_full_name: "原客户有限公司",
        taxpayer_id: "TAX001",
        requires_quotation_signing: true,
        project_prefix: "C0001",
        status: "ACTIVE",
        version: 3,
      }],
    },
    response: new Response(),
  });
  patch.mockResolvedValue({
    data: {
      customer_id: 1,
      customer_code: "KH000001",
      customer_name: "新名称",
      project_prefix: "C0001",
      status: "ACTIVE",
    },
    response: new Response(),
  });
  render(
    <AppProviders>
      <MasterDataPage kind="customers" capabilities={{ ...legacyCapabilities, manage_customers: true }} />
    </AppProviders>,
  );

  fireEvent.click(await screen.findByRole("button", { name: "管理客户" }));
  const dialog = screen.getByRole("dialog", { name: "管理客户" });
  expect(dialog).toBeInTheDocument();
  expect(screen.getByRole("checkbox", { name: "是否需要签单" })).toBeChecked();
  expect(screen.getByRole("textbox", { name: "客户编码" })).toBeDisabled();
  expect(screen.getByRole("textbox", { name: "项目编号前缀" })).toBeDisabled();
  fireEvent.change(screen.getByRole("textbox", { name: "客户名称" }), {
    target: { value: "新名称" },
  });
  fireEvent.click(screen.getByRole("button", { name: "保存客户" }));

  await waitFor(() =>
    expect(patch).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/customers/{customer_id}",
      expect.objectContaining({
        params: { path: { customer_id: 1 } },
        body: { customer_name: "新名称", version: 3 },
      }),
    ),
  );
});

it.each([
  ["people", "人员", 403],
  ["people", "人员", 404],
  ["customers", "客户", 403],
  ["customers", "客户", 404],
] as const)(
  "clears the %s editor after a searched list returns %s %s",
  async (kind, title, status) => {
    let denied = false;
    get.mockImplementation(async () =>
      denied
        ? {
            error: { detail: "不可访问" },
            response: new Response(null, { status }),
          }
        : {
            data: {
              count: 1,
              items: [
                kind === "people"
                  ? {
                      person_id: 1,
                      employee_no: "PRIVATE001",
                      name: "敏感人员姓名",
                      status: "ACTIVE",
                      person_type: "INTERNAL",
                    }
                  : {
                      customer_id: 1,
                      customer_code: "PRIVATE001",
                      customer_name: "敏感客户名称",
                      project_prefix: "PRIVATE",
                      status: "ACTIVE",
                    },
              ],
            },
            response: new Response(),
          },
    );
    render(
      <AppProviders>
        <MasterDataPage kind={kind} capabilities={{ ...legacyCapabilities, manage_people: true, manage_customers: true }} />
      </AppProviders>,
    );
    fireEvent.click(
      await screen.findByRole("button", { name: kind === "customers" ? "管理客户" : "编辑人员" }),
    );
    expect(screen.getByDisplayValue("PRIVATE001")).toBeInTheDocument();
    denied = true;
    const search = screen.getByLabelText(`搜索${title}`);
    fireEvent.change(search, { target: { value: "其他记录" } });
    fireEvent.keyDown(search, { key: "Enter", code: "Enter", charCode: 13 });
    expect(await screen.findByText(/已清除页面资料/)).toBeInTheDocument();
    expect(screen.queryByDisplayValue("PRIVATE001")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: `保存${title}` }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(kind === "people" ? "敏感人员姓名" : "敏感客户名称"),
    ).not.toBeInTheDocument();

    // A subsequent successful read must not resurrect the discarded editor copy.
    denied = false;
    fireEvent.click(screen.getByRole("button", { name: /^重\s*试$/ }));
    expect(
      await screen.findByRole("button", { name: kind === "customers" ? "管理客户" : "编辑人员" }),
    ).toBeInTheDocument();
    expect(screen.queryByDisplayValue("PRIVATE001")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: `保存${title}` }),
    ).not.toBeInTheDocument();
  },
);

it('shows independently verified probation and conversion date in the people master', async () => {
  get.mockResolvedValue({ data: { count: 2, items: [{ person_id: 8, employee_no: 'E8', name: '已核实员工', status: 'ACTIVE', probation_status: 'REGULAR', conversion_date: '2026-10-19' }, { person_id: 9, employee_no: 'E9', name: '历史员工', status: 'ACTIVE' }] }, response: new Response() });
  render(<AppProviders><MasterDataPage kind="people" capabilities={{ ...legacyCapabilities, manage_people: true }} /></AppProviders>);
  expect(await screen.findByText('已转正')).toBeInTheDocument();
  expect(screen.getByText('2026-10-19')).toBeInTheDocument();
  expect(screen.getByRole('columnheader', { name: '试用阶段' })).toBeInTheDocument();
  expect(screen.queryByText('试用期')).not.toBeInTheDocument();
});

const customer = { customer_id: 1, customer_code: "KH000001", customer_name: "待删除客户", version: 1, project_prefix: "C0001", status: "ACTIVE" };
async function openCustomerDelete() {
  get.mockResolvedValue({ data: { count: 1, items: [customer] }, response: new Response() });
  render(<AppProviders><MasterDataPage kind="customers" capabilities={{ ...legacyCapabilities, manage_customers: true }} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "管理客户" }));
  fireEvent.click(screen.getByRole("button", { name: "删除客户" }));
  return screen.getByText("确认删除客户").closest<HTMLElement>('[role="dialog"]')!;
}
it("confirms customer identity and allows cancelling without DELETE", async () => {
  const dialog = await openCustomerDelete();
  expect(within(dialog).getByText(/待删除客户.*KH000001/)).toBeInTheDocument();
  expect(within(dialog).getByText(/不可恢复/)).toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole("button", { name: "取消删除" }));
  expect(remove).not.toHaveBeenCalled();
  expect(screen.getByRole("dialog", { name: "管理客户" })).toBeInTheDocument();
});
it("deletes once, locks save and close while pending, then refreshes the list", async () => {
  let complete!: (value: unknown) => void;
  remove.mockImplementation(() => new Promise(resolve => { complete = resolve; }));
  const dialog = await openCustomerDelete();
  const confirm = within(dialog).getByRole("button", { name: "确认删除" });
  fireEvent.click(confirm); fireEvent.click(confirm);
  expect(remove).toHaveBeenCalledExactlyOnceWith("/api/v1/annotation-projects/customers/{customer_id}", { params: { path: { customer_id: 1 } }, body: { version: 1 } });
  expect(screen.getByText("保存客户").closest("button")).toBeDisabled();
  expect(within(dialog).getByRole("button", { name: "取消删除" })).toBeDisabled();
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  await act(async () => complete({ data: { customer_id: 1, deleted: true }, response: new Response() }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(await screen.findByText("暂无客户")).toBeInTheDocument();
});
it("keeps the editor and suggests deactivation when a referenced customer cannot be deleted", async () => {
  remove.mockResolvedValue({ error: { detail: "客户已有业务引用，请改为停用" }, response: new Response(null, { status: 409 }) });
  const dialog = await openCustomerDelete();
  fireEvent.click(within(dialog).getByRole("button", { name: "确认删除" }));
  expect(await screen.findByText(/客户已有业务引用，请改为停用/)).toBeInTheDocument();
  expect(screen.getByText("保存客户")).toBeInTheDocument();
});
it("discards the delete confirmation immediately when permissions change", async () => {
  await openCustomerDelete();
  get.mockImplementation(() => new Promise(() => {}));
  act(() => window.dispatchEvent(new Event("erp:permissions-changed")));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(remove).not.toHaveBeenCalled();
});

it("returns to the previous page after deleting its last customer", async () => {
  let deleted = false;
  get.mockImplementation(async (_path, options) => ({ data: {
    count: deleted ? 20 : 21,
    items: options.params.query.offset === 20 ? (deleted ? [] : [customer]) : [{ ...customer, customer_id: 2, customer_name: "前页客户" }],
  }, response: new Response() }));
  remove.mockImplementation(async () => { deleted = true; return { data: { customer_id: 1, deleted: true }, response: new Response() }; });
  render(<AppProviders><MasterDataPage kind="customers" capabilities={{ ...legacyCapabilities, manage_customers: true }} /></AppProviders>);
  await screen.findByText("前页客户");
  fireEvent.click(screen.getByTitle("2"));
  await screen.findByText("待删除客户");
  fireEvent.click(screen.getByRole("button", { name: "管理客户" }));
  fireEvent.click(screen.getByRole("button", { name: "删除客户" }));
  const dialog = screen.getByText("确认删除客户").closest<HTMLElement>('[role="dialog"]')!;
  fireEvent.click(within(dialog).getByRole("button", { name: "确认删除" }));
  expect(await screen.findByText("前页客户")).toBeInTheDocument();
  expect(get).toHaveBeenLastCalledWith("/api/v1/annotation-projects/customers", expect.objectContaining({ params: { query: { search: "", offset: 0, limit: 20 } } }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});


it("restores customer list filters and carries them through row navigation", async () => {
  const source = "/finance/customers?customer_search=详情&customer_page=2";
  window.history.replaceState(null, "", source);
  get.mockResolvedValue({ data: { count: 41, items: [{ customer_id: 7, customer_code: "KH7", customer_name: "详情客户", customer_full_name: "详情客户有限公司", status: "ACTIVE" }] }, response: new Response() });
  const navigate = vi.fn();
  render(<AppProviders><MasterDataPage kind="customers" capabilities={{ ...legacyCapabilities, manage_customers: true }} navigate={navigate} /></AppProviders>);
  await screen.findByRole("link", { name: "详情客户" });
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/customers", expect.objectContaining({ params: { query: { search: "详情", offset: 20, limit: 20 } } }));
  expect(screen.getByRole("searchbox", { name: "搜索客户" })).toHaveValue("详情");
  fireEvent.click(screen.getByText("详情客户"));
  expect(navigate).toHaveBeenCalledOnce();
  const destination = new URL(navigate.mock.calls[0][0], window.location.origin);
  expect(destination.pathname).toBe("/finance/customers/7");
  expect(destination.searchParams.get("return_to")).toBe(new URL(source, window.location.origin).pathname + new URL(source, window.location.origin).search);
});


it("keeps personnel names clickable without an avatar or initial", async () => {
  const src = "/api/v1/iam/avatar/" + "b".repeat(64) + "?person_id=8";
  get.mockResolvedValue({ data: { count: 1, items: [
    { person_id: 8, employee_no: "E008", name: "头像员工", avatar_url: src, employment_status: "EMPLOYED" },
    { person_id: 9, employee_no: "E009", name: "未绑定员工", employment_status: "EMPLOYED" },
  ] }, response: new Response() });
  const navigate = vi.fn();
  const caps = { ...legacyCapabilities, permissions_mode: "GRANULAR" as const, operations: { "hr.view_people": true } };
  render(<AppProviders><MasterDataPage kind="people" capabilities={caps} navigate={navigate} /></AppProviders>);
  const name = await screen.findByRole("link", { name: "头像员工" });
  expect(name).toHaveAttribute("href", "/people/8");
  expect(screen.getByRole("link", { name: "未绑定员工" })).toBeVisible();
  expect(document.querySelector(".erp-person-avatar")).toBeNull();
  fireEvent.click(name);
  expect(navigate).toHaveBeenCalledWith("/people/8");
});

it("shows the standard personnel columns and switches the employment status tab", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ person_id: 8, employee_no: null, employment_type: "INTERN", name: "筛选员工", employment_status: "EMPLOYED", probation_status: "PROBATION", personnel_stage: "PROBATION" }] }, response: new Response() });
  render(<AppProviders><MasterDataPage kind="people" capabilities={{ ...legacyCapabilities, permissions_mode: "GRANULAR", operations: { "hr.view_people": true } }} /></AppProviders>);
  const row = (await screen.findByText("筛选员工")).closest("tr")!;
  expect(within(row).getByText("实习生")).toBeInTheDocument();
  expect(within(row).queryByText("INTERN")).not.toBeInTheDocument();
  expect(within(row).getAllByText("—")[0].closest(".erp-code-value")).toBeNull();
  expect(within(row).getByText("试用期")).toBeInTheDocument();
  expect(within(row).getByText("待核对")).toBeInTheDocument();
  expect(screen.getAllByRole("columnheader").map(header => header.textContent)).toEqual([
    "员工编号", "员工姓名", "员工类型", "所属部门", "岗位", "人员成本级别", "工作地点", "直属经理",
    "在职状态", "人员阶段", "入职日期", "在岗时长", "入职合同状态", "操作",
  ]);
  expect(screen.queryByRole("combobox", { name: "筛选在职状态" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "离职中" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/hr/people", expect.objectContaining({
    params: { query: expect.objectContaining({ employment_status: "LEAVING", offset: 0 }) },
  })));
});

it("combines department and employment type filters without clearing the other selection", async () => {
  get.mockClear();
  get.mockResolvedValue({
    data: {
      count: 0, items: [],
      filter_options: { departments: [{ id: 7, name: "测试部门", code: "D7" }], positions: [], work_locations: [], employment_types: ["FULL_TIME"] },
    },
    response: new Response(),
  });
  render(<AppProviders><MasterDataPage kind="people" capabilities={{ ...legacyCapabilities, permissions_mode: "GRANULAR", operations: { "hr.view_people": true } }} /></AppProviders>);
  fireEvent.mouseDown(await screen.findByRole("combobox", { name: "筛选所属部门" }));
  fireEvent.click(await screen.findByText("测试部门（D7）"));
  fireEvent.mouseDown(await screen.findByRole("combobox", { name: "筛选员工类型" }));
  fireEvent.click(await screen.findByText("全职"));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/hr/people", expect.objectContaining({
    params: { query: expect.objectContaining({ department_id: 7, employment_type: "FULL_TIME", offset: 0 }) },
  })));
  expect(get.mock.calls.filter(([path, options]) => path === "/api/v1/hr/people" && options?.params?.query?.include_filter_options)).toHaveLength(1);
  act(() => window.dispatchEvent(new Event("erp:permissions-changed")));
  await waitFor(() => expect(get.mock.calls.filter(([path, options]) => path === "/api/v1/hr/people" && options?.params?.query?.include_filter_options)).toHaveLength(2));
});

it("collapses advanced personnel filters by default and shows the active filter count badge", async () => {
  get.mockResolvedValue({
    data: { count: 0, items: [], filter_options: { departments: [], positions: [], work_locations: [{ id: 3, name: "重庆", code: "CQ" }], employment_types: ["INTERN"] } },
    response: new Response(),
  });
  render(<AppProviders><MasterDataPage kind="people" capabilities={{ ...legacyCapabilities, permissions_mode: "GRANULAR", operations: { "hr.view_people": true } }} /></AppProviders>);
  await screen.findByRole("button", { name: /高级筛选/ });
  expect(screen.queryByRole("combobox", { name: "筛选工作地点" })).not.toBeInTheDocument();
  expect(screen.getByRole("checkbox", { name: "仅看待补标签" })).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: /高级筛选/ }));
  fireEvent.mouseDown(await screen.findByRole("combobox", { name: "筛选工作地点" }));
  fireEvent.click(await screen.findByText("重庆（CQ）"));
  fireEvent.mouseDown(await screen.findByRole("combobox", { name: "筛选人员阶段" }));
  fireEvent.click(await screen.findByText("试用期"));

  expect(await screen.findByRole("button", { name: /高级筛选（2）/ })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /重\s*置/ }));
  expect(await screen.findByRole("button", { name: /高级筛选/ })).not.toHaveTextContent("（");
});


it("renders confirmed personnel stage and only flags an explicitly unsigned contract", async () => {
  get.mockResolvedValue({ data: { count: 2, items: [
    { person_id: 8, employee_no: "E8", name: "实习人员", personnel_stage: "INTERNSHIP", onboarding_contract_status: "UNSIGNED" },
    { person_id: 9, employee_no: "E9", name: "返聘人员", personnel_stage: "REEMPLOYED", onboarding_contract_status: "SIGNED" },
  ] }, response: new Response() });
  render(<AppProviders><MasterDataPage kind="people" capabilities={{ ...legacyCapabilities, permissions_mode: "GRANULAR", operations: { "hr.view_people": true } }} /></AppProviders>);
  const intern = within((await screen.findByText("实习人员")).closest("tr")!);
  expect(intern.getByText("实习期")).toBeInTheDocument();
  expect(intern.getByText("合同未签署")).toBeInTheDocument();
  const reemployed = within(screen.getByText("返聘人员").closest("tr")!);
  expect(reemployed.getByText("劳务返聘")).toBeInTheDocument();
  expect(reemployed.queryByText("合同未签署")).not.toBeInTheDocument();
});


it("checks a historical employee number without creating a personnel record", async () => {
  get.mockImplementation((path: string) => Promise.resolve({
    data: path.includes("historical-person-check") ? { already_recorded: true } : { count: 0, items: [] },
    response: new Response(),
  }));
  render(<AppProviders><MasterDataPage kind="people" capabilities={{
    ...legacyCapabilities, permissions_mode: "GRANULAR", operations: { "hr.view_people": true, "hr.create_person": true },
  }} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: /维护工具/ }));
  fireEvent.click(await screen.findByText("历史人员补录预检"));
  const dialog = within(await screen.findByRole("dialog"));
  fireEvent.change(dialog.getByLabelText("原员工编号"), { target: { value: "MCE00000123" } });
  fireEvent.click(dialog.getByRole("button", { name: "核对主库" }));
  expect(await dialog.findByText("该编号已有人员档案，请核对原档案")).toBeInTheDocument();
  expect(get).toHaveBeenLastCalledWith("/api/v1/hr/historical-person-check", {
    params: { query: { employee_no: "MCE00000123" } },
  });
});

it("previews a historical record before submitting the confirmed data", async () => {
  post.mockClear();
  get.mockImplementation((path: string) => Promise.resolve({
    data: path.includes("historical-people/options")
      ? {
          companies: [{ id: 1, name: "测试公司" }],
          departments: [{ id: 2, name: "测试部门", company_id: 1 }],
          positions: [{ id: 3, name: "测试岗位", company_id: 1, department_id: 2 }],
        }
      : { count: 0, items: [] },
    response: new Response(),
  }));
  post.mockImplementation((path: string) => Promise.resolve({
    data: path.endsWith("/preview")
      ? { company: "测试公司", department: "测试部门", position: "测试岗位", preview_token: "checked" }
      : { person_id: 9, assignment_id: 10 },
    response: new Response(),
  }));
  const onImported = vi.fn();
  render(<AppProviders><HistoricalPersonImport employeeNo="MCE00000125" evidence={{
    status: "verified",
    issue: null,
    source_reference: "archive-125",
    account_evidence_reference: "account-125",
    name: "历史测试人员",
    hire_date: "2020-01-01",
    employment_type: "FULL_TIME",
    employment_status: "在职",
    company_name: "测试公司",
    department_name: "测试部门",
    position_name: "测试岗位",
  }} onImported={onImported} /></AppProviders>);
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/hr/historical-people/options", expect.any(Object)));
  fireEvent.change(screen.getByLabelText("当前任职的原生效日期"), { target: { value: "2021-03-05" } });
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByRole("button", { name: "预览补录" }));
  expect(await screen.findByText("测试公司 / 测试部门 / 测试岗位")).toBeInTheDocument();
  expect(post).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", { name: "确认补录" }));
  await waitFor(() => expect(onImported).toHaveBeenCalledWith(9));
  expect(post).toHaveBeenLastCalledWith("/api/v1/hr/historical-people", {
    body: expect.objectContaining({ employee_no: "MCE00000125", hire_date: "2020-01-01", preview_token: "checked" }),
  });
});

it("offers STUDENT_INTERN, FORMER_INTERN, PART_TIME_LABOR, and CONTRACTOR options in HistoricalPersonImport", async () => {
  get.mockResolvedValue({
    data: { companies: [], departments: [], positions: [] },
    response: new Response(),
  });
  render(<AppProviders><HistoricalPersonImport employeeNo="MCE00000999" onImported={vi.fn()} /></AppProviders>);
  const empSelect = await screen.findByRole("combobox", { name: "原用工类型" });
  fireEvent.mouseDown(empSelect);
  for (const label of ["全职", "在校实习生", "往届实习生", "兼职劳务", "外包/劳务", "返聘"]) {
    expect(await screen.findByText(label, { selector: ".ant-select-item-option-content" })).toBeInTheDocument();
  }
});

it("triggers batch Feishu personnel source sync from the personnel master header", async () => {
  post.mockReset();
  get.mockResolvedValue({ data: { count: 1, items: [{ person_id: 1, employee_no: "MCE0001", name: "张一", status: "ACTIVE" }] }, response: new Response() });
  post.mockResolvedValue({
    data: { state: "completed", total_people: 10, source_records: 12, synced: 9, unmatched: 1, ambiguous: 0, synced_at: "2026-12-02T09:00:00Z" },
    response: new Response(),
  });
  render(<AppProviders><MasterDataPage kind="people" capabilities={{ ...legacyCapabilities, permissions_mode: "GRANULAR", operations: { "hr.view_people": true } }} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "同步人员" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/hr/people/feishu-source/sync", {}));
  expect(await screen.findByText(/飞书人员来源同步完成：已同步 9 人/)).toBeVisible();
});

it("persists people filters per account, supports explicit URL override, clears conditions and uses SPA sync link", async () => {
  const navigate = vi.fn();
  const caps = { ...legacyCapabilities, permissions_mode: "GRANULAR" as const, operations: { "hr.view_people": true } };
  get.mockResolvedValue({
    data: {
      count: 25,
      items: [{ person_id: 8, employee_no: "E8", name: "持久化员工", status: "ACTIVE", employment_status: "LEAVING" }],
      filter_options: { departments: [], positions: [], work_locations: [], employment_types: [] },
    },
    response: new Response(),
  });
  const first = render(
    <AppProviders>
      <PilotNavigationProvider path="/people" userId={1}>
        <MasterDataPage kind="people" capabilities={caps} manageDirectorySync navigate={navigate} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText("持久化员工");
  fireEvent.click(screen.getByRole("button", { name: /维护工具/ }));
  const syncLink = await screen.findByRole("link", { name: "飞书同步中心" });
  fireEvent.click(syncLink);
  expect(navigate).toHaveBeenCalledWith("/directory-sync");

  const search = screen.getByRole("searchbox", { name: "搜索人员" });
  fireEvent.change(search, { target: { value: "E8" } });
  fireEvent.keyDown(search, { key: "Enter", code: "Enter", charCode: 13 });
  fireEvent.click(await screen.findByRole("tab", { name: "离职中" }));
  fireEvent.click(await screen.findByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/hr/people", expect.objectContaining({
    params: { query: expect.objectContaining({ search: "E8", employment_status: "LEAVING", offset: 20 }) },
  })));
  first.unmount();

  // Remount under same account restores search, employment status tab, and page.
  const second = render(
    <AppProviders>
      <PilotNavigationProvider path="/people" userId={1}>
        <MasterDataPage kind="people" capabilities={caps} navigate={navigate} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText("持久化员工");
  expect(screen.getByRole("searchbox", { name: "搜索人员" })).toHaveValue("E8");
  expect(screen.getByRole("tab", { name: "离职中" })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByTitle("2")).toHaveClass("ant-pagination-item-active");
  expect(get).toHaveBeenLastCalledWith("/api/v1/hr/people", expect.objectContaining({
    params: { query: expect.objectContaining({ search: "E8", employment_status: "LEAVING", offset: 20 }) },
  }));
  second.unmount();

  // Explicit URL search overrides cached session state.
  window.history.replaceState(null, "", "/people?search=URL-OVERRIDE");
  const third = render(
    <AppProviders>
      <PilotNavigationProvider path="/people" userId={1}>
        <MasterDataPage kind="people" capabilities={caps} navigate={navigate} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText("持久化员工");
  expect(screen.getByRole("searchbox", { name: "搜索人员" })).toHaveValue("URL-OVERRIDE");
  expect(screen.getByRole("tab", { name: "全部" })).toHaveAttribute("aria-selected", "true");
  expect(get).toHaveBeenLastCalledWith("/api/v1/hr/people", expect.objectContaining({
    params: { query: expect.objectContaining({ search: "URL-OVERRIDE", offset: 0 }) },
  }));
  expect(get.mock.calls.at(-1)?.[1]?.params?.query?.employment_status).toBeUndefined();
  fireEvent.click(screen.getByRole("button", { name: /重\s*置/ }));
  await waitFor(() => expect(screen.getByRole("searchbox", { name: "搜索人员" })).toHaveValue(""));
  expect(screen.getByRole("tab", { name: "在职" })).toHaveAttribute("aria-selected", "true");
  expect(window.location.search).toBe("");
  third.unmount();

  // Different account starts clean (account isolation).
  const other = render(
    <AppProviders>
      <PilotNavigationProvider path="/people" userId={2}>
        <MasterDataPage kind="people" capabilities={caps} navigate={navigate} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText("持久化员工");
  expect(screen.getByRole("searchbox", { name: "搜索人员" })).toHaveValue("");
  expect(screen.getByRole("tab", { name: "在职" })).toHaveAttribute("aria-selected", "true");
  other.unmount();
});

it("persists customer search and page across bare-path return and isolates accounts", async () => {
  window.history.replaceState(null, "", "/finance/customers");
  get.mockResolvedValue({ data: { count: 41, items: [{ customer_id: 7, customer_code: "KH7", customer_name: "详情客户", status: "ACTIVE" }] }, response: new Response() });
  const first = render(
    <AppProviders>
      <PilotNavigationProvider path="/finance/customers" userId={1}>
        <MasterDataPage kind="customers" capabilities={{ ...legacyCapabilities, manage_customers: true }} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText("详情客户");
  const search = screen.getByRole("searchbox", { name: "搜索客户" });
  fireEvent.change(search, { target: { value: "详情" } });
  fireEvent.keyDown(search, { key: "Enter", code: "Enter", charCode: 13 });
  fireEvent.click(await screen.findByTitle("2"));
  await waitFor(() => expect(window.location.search).toContain("customer_search="));
  expect(window.location.search).toContain("customer_page=2");
  first.unmount();

  // Bare breadcrumb/sidebar return restores from session cache and mirrors URL.
  window.history.replaceState(null, "", "/finance/customers");
  const restored = render(
    <AppProviders>
      <PilotNavigationProvider path="/finance/customers" userId={1}>
        <MasterDataPage kind="customers" capabilities={{ ...legacyCapabilities, manage_customers: true }} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText("详情客户");
  expect(screen.getByRole("searchbox", { name: "搜索客户" })).toHaveValue("详情");
  expect(screen.getByTitle("2")).toHaveClass("ant-pagination-item-active");
  await waitFor(() => expect(window.location.search).toContain("customer_page=2"));
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  await waitFor(() => expect(screen.getByRole("searchbox", { name: "搜索客户" })).toHaveValue(""));
  expect(window.location.search).toBe("");
  restored.unmount();
});

it("blocks whitespace-only customer names before sending a create request", async () => {
  post.mockReset();
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  render(<AppProviders><MasterDataPage kind="customers" capabilities={{ ...legacyCapabilities, manage_customers: true }} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新建客户" }));
  fireEvent.change(screen.getByLabelText("客户名称"), { target: { value: "   " } });
  fireEvent.change(screen.getByLabelText("项目编号前缀"), { target: { value: "MC" } });
  fireEvent.click(screen.getByRole("button", { name: "保存客户" }));
  expect(await screen.findByText("请填写客户名称")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("filters people by direct manager in advanced filters and passes manager_id to the API", async () => {
  get.mockResolvedValue({
    data: {
      count: 0,
      items: [],
      filter_options: {
        departments: [],
        positions: [],
        work_locations: [],
        managers: [{ id: 88, name: "张经理", code: "MCE0088" }],
        employment_types: [],
      },
    },
    response: new Response(),
  });
  render(<AppProviders><MasterDataPage kind="people" capabilities={{ ...legacyCapabilities, permissions_mode: "GRANULAR", operations: { "hr.view_people": true } }} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: /高级筛选/ }));
  fireEvent.mouseDown(await screen.findByRole("combobox", { name: "筛选直属经理" }));
  fireEvent.click(await screen.findByText("张经理（MCE0088）"));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/hr/people",
    expect.objectContaining({ params: { query: expect.objectContaining({ manager_id: 88 }) } }),
  ));
  expect(await screen.findByRole("button", { name: /高级筛选（1）/ })).toBeInTheDocument();
});

it("defaults standard people to EMPLOYED, removes vertical borders, enables sticky table, and persists filters across unmount", async () => {
  get.mockResolvedValue({
    data: {
      count: 35,
      items: Array.from({ length: 20 }, (_, idx) => ({
        person_id: idx + 1,
        employee_no: `MCE0${idx + 1}`,
        name: `在职员工${idx + 1}`,
        status: "ACTIVE",
        employment_status: "EMPLOYED",
      })),
      filter_options: {
        departments: [],
        positions: [],
        work_locations: [],
        managers: [{ id: 88, name: "张经理", code: "MCE0088" }],
        employment_types: [],
      },
    },
    response: new Response(),
  });
  const granularCaps = {
    ...legacyCapabilities,
    permissions_mode: "GRANULAR" as const,
    operations: { "hr.view_people": true },
  };
  const first = render(
    <AppProviders>
      <PilotNavigationProvider path="/people" userId={1}>
        <MasterDataPage kind="people" capabilities={granularCaps} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText("在职员工1");
  expect(get).toHaveBeenLastCalledWith(
    "/api/v1/hr/people",
    expect.objectContaining({ params: { query: expect.objectContaining({ employment_status: "EMPLOYED", offset: 0 }) } }),
  );
  expect(screen.getByRole("tab", { name: "在职" })).toHaveAttribute("aria-selected", "true");
  expect(first.container.querySelector(".ant-table-bordered")).toBeNull();
  expect(first.container.querySelector(".erp-sticky-list")).not.toBeNull();

  fireEvent.click(screen.getByRole("tab", { name: "全部" }));
  fireEvent.click(await screen.findByRole("button", { name: /高级筛选/ }));
  fireEvent.mouseDown(await screen.findByRole("combobox", { name: "筛选直属经理" }));
  fireEvent.click(await screen.findByText("张经理（MCE0088）"));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/hr/people",
    expect.objectContaining({ params: { query: expect.objectContaining({ manager_id: 88, offset: 0 }) } }),
  ));

  first.unmount();
  get.mockClear();
  render(
    <AppProviders>
      <PilotNavigationProvider path="/people" userId={1}>
        <MasterDataPage kind="people" capabilities={granularCaps} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText("在职员工1");
  expect(get).toHaveBeenLastCalledWith(
    "/api/v1/hr/people",
    expect.objectContaining({ params: { query: expect.objectContaining({ manager_id: 88 }) } }),
  );
  expect(screen.getByRole("button", { name: /高级筛选（1）/ })).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: /重\s*置/ }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/hr/people",
    expect.objectContaining({ params: { query: expect.objectContaining({ employment_status: "EMPLOYED", offset: 0 }) } }),
  ));
});

it("falls back to probation_start_date in people master when hire_date is empty", async () => {
  get.mockResolvedValue({
    data: {
      count: 2,
      items: [
        {
          person_id: 21,
          employee_no: "MCE00000002",
          name: "肖顺样例",
          status: "ACTIVE",
          hire_date: null,
          probation_start_date: "2024-12-23",
        },
        {
          person_id: 22,
          employee_no: "MCE00000003",
          name: "正式日期样例",
          status: "ACTIVE",
          hire_date: "2024-11-01",
          probation_start_date: "2024-12-23",
        },
      ],
    },
    response: new Response(),
  });
  render(
    <AppProviders>
      <MasterDataPage kind="people" capabilities={{ ...legacyCapabilities, manage_people: true }} />
    </AppProviders>,
  );
  expect(await screen.findByText("肖顺样例")).toBeInTheDocument();
  expect(screen.getByText("2024-12-23")).toBeInTheDocument();
  expect(screen.getByText("2024-11-01")).toBeInTheDocument();
});

it("keeps sticky left-fixed headers (员工编号, 员工姓名) stacked above scrolling headers in people master data", async () => {
  get.mockResolvedValue({
    data: {
      count: 1,
      items: [{
        person_id: 91,
        employee_no: "MCE00000091",
        name: "固定表头测试员",
        status: "ACTIVE",
        employment_status: "EMPLOYED",
        employment_type: "FULL_TIME",
        position_name: "算法标注工程师",
        current_department: { id: 10, name: "AI数据交付中心", code: "D10" },
        current_work_location: { id: 1, name: "渝-汉国中心", code: "L1" },
      }],
    },
    response: new Response(),
  });
  const granularCaps = {
    ...legacyCapabilities,
    permissions_mode: "GRANULAR" as const,
    operations: { "hr.view_people": true },
  };
  const uiCss = readFileSync("../../packages/ui/src/styles.css", "utf8");
  const theadRules = uiCss.match(/\.erp-table-region \.ant-table-thead > tr > th[\s\S]*?\}/g) ?? [];
  expect(theadRules.length).toBeGreaterThanOrEqual(2);
  const fixedHeaderRule = theadRules.find((rule) => rule.includes(".ant-table-cell-fix-start"));
  expect(fixedHeaderRule).toBeDefined();
  for (const selector of [
    ".ant-table-cell-fix",
    ".ant-table-cell-fix-start",
    ".ant-table-cell-fix-end",
    ".ant-table-cell-fix-left",
    ".ant-table-cell-fix-right",
  ]) {
    expect(fixedHeaderRule).toContain(selector);
  }
  expect(fixedHeaderRule).toMatch(/z-index:\s*4\s*;/);
  expect(fixedHeaderRule).toMatch(/background:\s*var\(--mmos-atmosphere-tableHead,\s*var\(--mmos-subtle\)\)\s*;/);

  const style = document.createElement("style");
  style.textContent = theadRules.join("\n");
  document.head.appendChild(style);
  try {
    const { container } = render(
      <AppProviders>
        <PilotNavigationProvider path="/people" userId={1}>
          <MasterDataPage kind="people" capabilities={granularCaps} />
        </PilotNavigationProvider>
      </AppProviders>,
    );
    await screen.findByText("固定表头测试员");
    const tableRegion = container.querySelector(".erp-table-region");
    expect(tableRegion).not.toBeNull();
    expect(tableRegion?.querySelector(".ant-table-sticky-holder")).not.toBeNull();

    const codeHeader = screen.getByRole("columnheader", { name: "员工编号" });
    const nameHeader = screen.getByRole("columnheader", { name: "员工姓名" });
    const deptHeader = screen.getByRole("columnheader", { name: "所属部门" });

    expect(codeHeader).toHaveClass("ant-table-cell-fix", "ant-table-cell-fix-start");
    expect(nameHeader).toHaveClass("ant-table-cell-fix", "ant-table-cell-fix-start");
    expect(deptHeader).not.toHaveClass("ant-table-cell-fix");

    expect(Number(getComputedStyle(codeHeader).zIndex)).toBe(4);
    expect(Number(getComputedStyle(nameHeader).zIndex)).toBe(4);
    expect(Number(getComputedStyle(deptHeader).zIndex)).toBe(3);
    expect(Number(getComputedStyle(codeHeader).zIndex)).toBeGreaterThan(Number(getComputedStyle(deptHeader).zIndex));
  } finally {
    style.remove();
  }
});

it("sanitizes inverted hire_from > hire_to persisted in sessionStorage so /people never locks up", async () => {
  const storageKey = "mmos:view-state:v1:u1:people.master";
  window.sessionStorage.setItem(
    storageKey,
    JSON.stringify({
      search: "",
      page: 1,
      identityMode: false,
      linkFilters: { login_state: "", hr_state: "" },
      peopleFilters: { hire_from: "2026-12-20", hire_to: "2026-12-01" },
    }),
  );
  get.mockResolvedValue({
    data: {
      count: 1,
      items: [{ person_id: 99, employee_no: "MCE099", employment_type: "FULL_TIME", name: "防锁死测试员", employment_status: "EMPLOYED" }],
    },
    response: new Response(),
  });
  const granularCaps = { ...legacyCapabilities, permissions_mode: "GRANULAR" as const, operations: { "hr.view_people": true } };
  render(
    <AppProviders>
      <PilotNavigationProvider path="/people" userId={1}>
        <MasterDataPage kind="people" capabilities={granularCaps} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByText("防锁死测试员")).toBeInTheDocument();
  const peopleCall = get.mock.calls.find(([path]) => path === "/api/v1/hr/people");
  expect(peopleCall?.[1]?.params?.query?.hire_from).toBeUndefined();
  expect(peopleCall?.[1]?.params?.query?.hire_to).toBeUndefined();
});

it("renders customer search and create button in one toolbar row and aligns customer modal actions bottom-right with placeholders", async () => {
  get.mockResolvedValue({
    data: {
      count: 1,
      items: [{
        customer_id: 7,
        customer_code: "KH000007",
        customer_name: "星辰科技",
        project_prefix: "XC",
        status: "ACTIVE",
        version: 1,
      }],
    },
    response: new Response(),
  });
  const { container } = render(
    <AppProviders>
      <MasterDataPage kind="customers" capabilities={{ ...legacyCapabilities, manage_customers: true }} />
    </AppProviders>,
  );
  await screen.findByText("星辰科技");
  expect(container.querySelector(".erp-scroll-list-toolbar")).toBeNull();
  const toolbar = screen.getByRole("search", { name: "客户管理筛选" });
  expect(toolbar).toHaveClass("commercial-toolbar", "customer-list-toolbar");
  expect(within(toolbar).getByRole("searchbox", { name: "搜索客户" })).toHaveAttribute(
    "placeholder",
    "搜索客户编号、名称、全称或税号",
  );
  const createBtn = within(toolbar).getByRole("button", { name: "新建客户" });
  expect(createBtn).toHaveClass("commercial-toolbar-action");

  fireEvent.click(createBtn);
  const createDialog = screen.getByRole("dialog", { name: "新建客户" });
  expect(within(createDialog).getByLabelText("客户名称")).toHaveAttribute("placeholder", "请输入客户名称");
  expect(within(createDialog).getByLabelText("项目编号前缀")).toHaveAttribute("placeholder", "例如 MC");
  const createFooter = createDialog.querySelector(".customer-modal-actions");
  expect(createFooter).not.toBeNull();
  const createButtons = Array.from(createFooter!.querySelectorAll("button")).map(btn => btn.textContent?.replace(/\s+/g, ""));
  expect(createButtons).toEqual(["取消", "保存客户"]);
  fireEvent.click(within(createDialog).getByRole("button", { name: /取\s*消/ }));

  fireEvent.click(screen.getByRole("button", { name: "管理客户" }));
  const editDialog = await screen.findByRole("dialog", { name: "管理客户" });
  expect(within(editDialog).getByLabelText("客户名称")).toHaveAttribute("placeholder", "请输入客户名称");
  const editFooter = editDialog.querySelector(".customer-modal-actions");
  expect(editFooter).not.toBeNull();
  expect(editFooter!.querySelector(".customer-modal-danger")).toHaveTextContent("删除客户");
  const editButtons = Array.from(editFooter!.querySelectorAll("button")).map(btn => btn.textContent?.replace(/\s+/g, ""));
  expect(editButtons).toEqual(["删除客户", "取消", "保存客户"]);
});
