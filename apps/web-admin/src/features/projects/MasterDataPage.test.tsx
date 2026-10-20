import { legacyCapabilities } from "../../test/fixtures";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { MasterDataPage } from "./MasterDataPage";

const { get, post, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: patch } }));

it("opens personnel creation in a dialog", async () => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  render(<AppProviders><MasterDataPage kind="people" capabilities={{ ...legacyCapabilities, manage_people: true }} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新建人员" }));
  expect(screen.getByRole("dialog", { name: "新建人员" })).toBeInTheDocument();
});

it("shows the current position in the personnel master", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ person_id: 8, employee_no: "E8", name: "张三", status: "ACTIVE", position_id: 2, position_name: "项目经理" }] }, response: new Response() });
  render(<AppProviders><MasterDataPage kind="people" capabilities={{ ...legacyCapabilities, manage_people: true }} /></AppProviders>);
  expect(await screen.findByText("项目经理")).toBeInTheDocument();
  expect(screen.getByText("人员主库")).toBeInTheDocument();
  expect(screen.queryByRole("columnheader", { name: "人员 ID" })).not.toBeInTheDocument();
  expect(screen.getByRole("columnheader", { name: "工号" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "编辑人员" }));
  expect(screen.getByRole("textbox", { name: "当前职位" })).toHaveValue("项目经理");
});

it('opens person detail by row and keyboard while preserving the independent edit action', async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ person_id: 8, employee_no: 'E8', name: '合成员工', status: 'ACTIVE', current_company: { id: 1, name: '合成公司', code: 'C1' }, current_department: { id: 2, name: '合成部门', code: 'D2' }, current_position: { id: 3, name: '项目经理', code: 'P3' }, position_name: '项目经理' }] }, response: new Response() });
  const navigate = vi.fn();
  render(<AppProviders><MasterDataPage kind="people" navigate={navigate} capabilities={{ ...legacyCapabilities, permissions_mode: 'GRANULAR', operations: { 'hr.view_people': true, 'hr.edit_person': true } }} /></AppProviders>);
  const row = (await screen.findByText('合成员工')).closest('tr')!;
  fireEvent.keyDown(row, { key: 'Enter' });
  fireEvent.click(screen.getByText('合成部门'));
  expect(navigate).toHaveBeenCalledTimes(2);
  expect(navigate).toHaveBeenLastCalledWith('/people/8');
  fireEvent.click(screen.getByRole('button', { name: '编辑人员' }));
  expect(await screen.findByRole('dialog', { name: '编辑人员' })).toBeInTheDocument();
  expect(navigate).toHaveBeenCalledTimes(2);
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
    expect(headers.slice(-4)).toEqual(["公司职位", "在职状态", "档案状态", "操作"]);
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

it("creates a customer in a dialog without asking for generated identifiers", async () => {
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
      <MasterDataPage kind="customers" />
    </AppProviders>,
  );

  fireEvent.click(await screen.findByRole("button", { name: "新建客户" }));
  const dialog = screen.getByRole("dialog", { name: "新建客户" });
  expect(dialog).toBeInTheDocument();
  fireEvent.click(screen.getByRole("checkbox", { name: "报价通过前必须完成签单确认" }));
  expect(screen.queryByRole("textbox", { name: "客户编码" })).not.toBeInTheDocument();
  expect(screen.queryByRole("textbox", { name: "项目编号前缀" })).not.toBeInTheDocument();
  fireEvent.change(screen.getByRole("textbox", { name: "客户名称" }), {
    target: { value: "新客户" },
  });
  fireEvent.click(screen.getByRole("button", { name: "保存客户" }));

  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/customers",
      expect.objectContaining({ body: { customer_name: "新客户", status: "ACTIVE", requires_quotation_signing: true } }),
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
        requires_quotation_signing: true,
        project_prefix: "C0001",
        status: "ACTIVE",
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
      <MasterDataPage kind="customers" />
    </AppProviders>,
  );

  fireEvent.click(await screen.findByRole("button", { name: "管理客户" }));
  const dialog = screen.getByRole("dialog", { name: "管理客户" });
  expect(dialog).toBeInTheDocument();
  expect(screen.getByRole("checkbox", { name: "报价通过前必须完成签单确认" })).toBeChecked();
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
        body: { customer_name: "新名称", status: "ACTIVE", requires_quotation_signing: true },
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
        <MasterDataPage kind={kind} capabilities={{ ...legacyCapabilities, manage_people: true }} />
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
