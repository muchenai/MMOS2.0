import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { AssignmentButton } from "./AssignmentButton";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });

it("loads assignment context without requesting over 100 people", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/assignments") ? { items: [] } : { company_id: 1, company_name: "公司", assignment_version: 0, departments: [], positions: [], managers: [] })));
  render(<AppProviders><AssignmentButton person={{ id: 7, name: "员工" }} canHistory canChange /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "任职管理" }));
  expect(await screen.findByRole("dialog", { name: /员工 · 任职管理/ })).toBeInTheDocument();
  await screen.findByRole("button", { name: "预览变更影响" });
  await waitFor(() => expect(get.mock.calls.some(([path, request]) => String(path) === "/api/v1/hr/people" && request?.params?.query?.limit > 100)).toBe(false));
});

it("shows the last day of the old assignment as the end date", async () => {
  get.mockResolvedValue(ok({ items: [
    { assignment_id: 1, effective_from: "2026-11-01", effective_to: "2026-11-20" },
    { assignment_id: 2, effective_from: "2026-11-20", effective_to: null },
  ] }));
  render(<AppProviders><AssignmentButton person={{ id: 7, name: "员工" }} canHistory canChange={false} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "任职管理" }));
  expect(await screen.findByText("2026-11-19")).toBeInTheDocument();
  expect(screen.getByText("2026-11-20")).toBeInTheDocument();
  expect(screen.getByText("当前")).toBeInTheDocument();
});

it("previews before confirming and preserves the exact command on a failed confirmation retry", async () => {
  get.mockClear();
  post.mockReset();
  const changed = vi.fn();
  get.mockResolvedValue(ok({ company_id: 1, company_name: "公司", assignment_version: 3,
    departments: [{ id: 2, name: "研发部", code: "D2", version: 1 }], positions: [], managers: [] }));
  post.mockResolvedValueOnce(ok({ person_id: 7, assignment_version: 3, authorization_revision: 8, preview_token: "signed-preview",
    before: { company_id: null, department_id: null, position_id: null, manager_id: null },
    after: { company_id: 1, department_id: 2, position_id: null, manager_id: null },
    operations_before: [], operations_after: [], potential_permissions: [], login_ready: false,
  })).mockResolvedValueOnce({ error: { detail: "版本冲突" }, response: new Response(null, { status: 409 }) }).mockResolvedValueOnce(ok({ result_version: 4 }));
  render(<AppProviders><AssignmentButton person={{ id: 7, name: "员工" }} canHistory={false} canChange onChanged={changed} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "任职管理" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "预览变更影响" })).toBeEnabled());
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "部门" }));
  fireEvent.click(await screen.findByText("研发部"));
  fireEvent.change(screen.getByRole("textbox", { name: "变更原因" }), { target: { value: "调岗" } });
  fireEvent.click(screen.getByRole("button", { name: "预览变更影响" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "确认变更" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "确认变更" }));
  await screen.findByText(/版本冲突/);
  expect(post).toHaveBeenCalledTimes(2);
  expect(post.mock.calls.map(([path]) => path)).toEqual([
    "/api/v1/hr/people/{person_id}/assignments/preview", "/api/v1/hr/people/{person_id}/assignments",
  ]);
  expect(changed).not.toHaveBeenCalled();
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  await waitFor(() => expect(screen.getByRole("button", { name: /确认变更/ })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: /确认变更/ }));
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  const command = post.mock.calls[0][1].body;
  expect(command).toEqual({ company_id: 1, department_id: 2, position_id: null, manager_id: null, expected_version: 3, idempotency_key: expect.any(String), reason: "调岗" });
  expect(post.mock.calls[0][0]).toBe("/api/v1/hr/people/{person_id}/assignments/preview");
  expect(post.mock.calls[1][1].body).toEqual({ ...command, preview_token: "signed-preview" });
  expect(post.mock.calls[2][1].body).toEqual(post.mock.calls[1][1].body);
});

it("loads a person's company context and requires an impact preview before saving", async () => {
  get.mockClear();
  post.mockClear();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/assignments") ? { items: [] } : {
    company_id: 1, company_name: "重庆沐晨人工智能科技有限公司", assignment_version: 3,
    departments: [{ id: 2, name: "研发部", code: "D2", version: 1 }],
    positions: [{ id: 4, name: "工程师", code: "P4", version: 1 }], managers: [],
  })));
  render(<AppProviders><AssignmentButton person={{ id: 7, name: "员工" }} canHistory canChange /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "任职管理" }));
  expect(await screen.findByText("重庆沐晨人工智能科技有限公司")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/hr/assignment-options", expect.objectContaining({ params: { query: { person_id: 7, search: "", limit: 100 } } }));
  expect(await screen.findByRole("button", { name: "预览变更影响" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "确认变更" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("keeps a company position on department changes and invalidates a preview when edited", async () => {
  post.mockReset();
  const context = { company_id: 1, company_name: "公司", assignment_version: 0,
    departments: [{ id: 2, name: "研发部", code: "D2", version: 1 }, { id: 3, name: "质量部", code: "D3", version: 1 }],
    positions: [{ id: 4, name: "工程师", code: "P4", version: 1 }], managers: [] };
  get.mockResolvedValue(ok(context));
  post.mockResolvedValue(ok({ person_id: 7, assignment_version: 0, authorization_revision: 1, preview_token: "preview",
    before: { company_id: null, department_id: null, position_id: null, manager_id: null },
    after: { company_id: 1, department_id: 2, position_id: 4, manager_id: null },
    operations_before: [], operations_after: [], potential_permissions: [], login_ready: false }));
  render(<AppProviders><AssignmentButton person={{ id: 7, name: "员工" }} canHistory={false} canChange /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "任职管理" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "预览变更影响" })).toBeEnabled());
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "职位" }));
  fireEvent.click(await screen.findByText("工程师"));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "部门" }));
  fireEvent.click(await screen.findByText("研发部"));
  fireEvent.change(screen.getByRole("textbox", { name: "变更原因" }), { target: { value: "调岗" } });
  fireEvent.click(screen.getByRole("button", { name: "预览变更影响" }));
  await waitFor(() => expect(screen.getByRole("button", { name: /确认变更/ })).toBeEnabled());
  expect(post.mock.calls[0][1].body.position_id).toBe(4);
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "部门" }));
  fireEvent.click(await screen.findByText("质量部"));
  expect(screen.queryByRole("button", { name: /确认变更/ })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "预览变更影响" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body).toEqual({ ...post.mock.calls[0][1].body, department_id: 3, idempotency_key: expect.any(String) });
  expect(post.mock.calls[1][1].body.idempotency_key).not.toBe(post.mock.calls[0][1].body.idempotency_key);
});


it("keeps readable history open when assignment options are denied", async () => {
  const refresh = vi.fn();
  window.addEventListener(PERMISSIONS_CHANGED_EVENT, refresh);
  try {
    get.mockImplementation((path: string) => Promise.resolve(path.endsWith("/assignments")
      ? ok({ items: [{ assignment_id: 9, department_name_snapshot: "历史部门" }] })
      : { error: { detail: "Forbidden" }, response: new Response(null, { status: 403 }) }));
    render(<AppProviders><AssignmentButton person={{ id: 7, name: "员工" }} canHistory canChange /></AppProviders>);
    fireEvent.click(screen.getByRole("button", { name: "任职管理" }));
    expect(await screen.findByText("当前账号无法调整该人员的任职。")).toBeInTheDocument();
    expect(await screen.findByText("历史部门")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "预览变更影响" })).not.toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
  } finally {
    window.removeEventListener(PERMISSIONS_CHANGED_EVENT, refresh);
  }
});

it("renders the full change_reason text inside a widened modal without ellipsis truncation", async () => {
  get.mockImplementation((path: string) => Promise.resolve(path.endsWith("/assignments")
    ? ok({ items: [{ assignment_id: 10, effective_from: "2026-01-01", department_name_snapshot: "研发部", change_reason: "QA16 脱敏续签样本范围" }] })
    : ok({ people: [], companies: [], departments: [], positions: [], managers: [] })));
  render(<AppProviders><AssignmentButton person={{ id: 7, name: "员工" }} canHistory canChange={false} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "任职管理" }));
  const reason = await screen.findByText("QA16 脱敏续签样本范围");
  expect(reason).toBeInTheDocument();
  expect(reason).not.toHaveClass("ant-table-cell-ellipsis");
});

it("previews an assignment change on LAN HTTP without crypto.randomUUID", async () => {
  const webCrypto = globalThis.crypto;
  vi.stubGlobal("crypto", { getRandomValues: webCrypto.getRandomValues.bind(webCrypto) });
  try {
    get.mockImplementation((path: string) => Promise.resolve(path.endsWith("/assignments")
      ? ok({ items: [] })
      : ok({ company_id: 1, company_name: "测试公司", assignment_version: 2, departments: [{ id: 5, name: "研发部", code: "D5", version: 1 }], positions: [], managers: [] })));
    post.mockResolvedValue(ok({
      person_id: 7, assignment_version: 2, authorization_revision: 8, preview_token: "tok-1",
      before: { company_id: null, department_id: null, position_id: null, manager_id: null },
      after: { company_id: 1, department_id: 5, position_id: null, manager_id: null },
      operations_before: [], operations_after: [], potential_permissions: [], login_ready: false,
    }));
    render(<AppProviders><AssignmentButton person={{ id: 7, name: "员工" }} canHistory={false} canChange /></AppProviders>);
    fireEvent.click(screen.getByRole("button", { name: "任职管理" }));
    fireEvent.mouseDown(await screen.findByRole("combobox", { name: "部门" }));
    fireEvent.click(await screen.findByText("研发部"));
    fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "组织调整" } });
    fireEvent.click(screen.getByRole("button", { name: "预览变更影响" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      "/api/v1/hr/people/{person_id}/assignments/preview",
      expect.objectContaining({ body: expect.objectContaining({ idempotency_key: expect.stringMatching(/^[0-9a-f-]{36}$/) }) }),
    ));
  } finally {
    vi.unstubAllGlobals();
  }
});

it("locks manager field as read-only for scheduled frontline staff and displays change_source in history", async () => {
  get.mockClear();
  post.mockReset();
  get.mockImplementation((path: string) =>
    Promise.resolve(
      ok(
        path.endsWith("/assignments")
          ? {
              items: [
                {
                  assignment_id: 21,
                  effective_from: "2026-12-01",
                  effective_to: null,
                  company_name_snapshot: "重庆沐晨",
                  department_name_snapshot: "标注一部",
                  position_name_snapshot: "标注员",
                  manager_name_snapshot: "PM甲",
                  change_source: "SCHEDULE_TRANSFER_SYNC",
                  change_reason: "正式换项生效联动直属经理",
                },
              ],
            }
          : {
              company_id: 1,
              company_name: "重庆沐晨",
              assignment_version: 5,
              current_department_id: 2,
              current_position_id: 4,
              current_manager_id: 99,
              current_manager_name: "PM甲",
              manager_locked: true,
              manager_lock_reason: "该人员归属由项目调配管理，请通过项目人员调配变更所属PM。",
              departments: [
                { id: 2, name: "标注一部", code: "D2", version: 1 },
                { id: 3, name: "标注二部", code: "D3", version: 1 },
              ],
              positions: [{ id: 4, name: "标注员", code: "P4", version: 1 }],
              managers: [],
            },
      ),
    ),
  );
  post.mockResolvedValueOnce(
    ok({
      person_id: 7,
      assignment_version: 5,
      authorization_revision: 9,
      preview_token: "lock-tok",
      before: { company_id: 1, department_id: 2, position_id: 4, manager_id: 99 },
      after: { company_id: 1, department_id: 3, position_id: 4, manager_id: 99 },
      operations_before: [],
      operations_after: [],
      potential_permissions: [],
      login_ready: false,
    }),
  );
  render(
    <AppProviders>
      <AssignmentButton person={{ id: 7, name: "一线员工" }} canHistory canChange />
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("button", { name: "任职管理" }));
  expect(
    await screen.findByText("该人员归属由项目调配管理，请通过项目人员调配变更所属PM。"),
  ).toBeInTheDocument();
  expect(await screen.findByText("正式换项联动")).toBeInTheDocument();
  expect(screen.getByRole("combobox", { name: "主管" })).toBeDisabled();
  expect(screen.getByRole("textbox", { name: "变更原因" })).toHaveAttribute(
    "placeholder",
    "请说明本次任职调整原因，最多 1000 字",
  );

  fireEvent.mouseDown(screen.getByRole("combobox", { name: "部门" }));
  fireEvent.click(await screen.findByText("标注二部"));
  fireEvent.change(screen.getByRole("textbox", { name: "变更原因" }), {
    target: { value: "调整部门编制" },
  });
  fireEvent.click(screen.getByRole("button", { name: "预览变更影响" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post.mock.calls[0][1].body).toMatchObject({
    company_id: 1,
    department_id: 3,
    position_id: 4,
    manager_id: 99,
    expected_version: 5,
    reason: "调整部门编制",
  });
});

it("DEEP-L03: renders clear placeholders for search, department, position, and manager fields", async () => {
  get.mockImplementation((path: string) =>
    Promise.resolve(
      ok(
        path.endsWith("/assignments")
          ? { items: [] }
          : {
              company_id: 1,
              company_name: "重庆沐晨",
              assignment_version: 1,
              departments: [{ id: 2, name: "研发部", code: "D2", version: 1 }],
              positions: [{ id: 4, name: "工程师", code: "P4", version: 1 }],
              managers: [{ id: 8, name: "主管甲", code: "M8", version: 1 }],
            },
      ),
    ),
  );
  render(
    <AppProviders>
      <AssignmentButton person={{ id: 7, name: "占位测试员" }} canHistory canChange />
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("button", { name: "任职管理" }));
  expect(await screen.findByPlaceholderText("输入名称或编号搜索")).toBeInTheDocument();
  expect(screen.getByText("请选择部门")).toBeInTheDocument();
  expect(screen.getByText("选填，请选择职位")).toBeInTheDocument();
  expect(screen.getByText("选填，请选择主管")).toBeInTheDocument();
});
