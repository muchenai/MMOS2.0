import { applicationFixture } from "../../test/fixtures";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ApplicationDetail } from "./ApplicationDetail";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

const { get, patch, post } = vi.hoisted(() => ({ get: vi.fn(), patch: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, PATCH: patch, POST: post } }));

const application = {
  ...applicationFixture,
  id: 9,
  requirement_id: 3,
  requirement_code: "REQ-2026-0031",
  responsible_pm_id: 4,
  status: "EDITING",
  version: 1,
  can_edit: true, can_submit: true, can_withdraw: true, can_direct_initiate: false, can_convert_to_direct: false, can_review: false, todo_id: null,
  project_id: null,
  project_code: null,
  review: null,
  snapshot: {
    name: "来源需求",
    project_name: "来源需求",
    main_project_name: "不应保留的手填主项目",
    customer_id: 5,
    customer_name: "来源客户",
    task_type: "标注",
    security_level: "L2",
    risk_level: "低",
    pm_name: "张 PM",
  },
};

beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation((path: string) => Promise.resolve({
    data: path.includes("/options/")
      ? { count: 1, items: [{ id: 5, label: "C5 · 来源客户" }] }
      : application,
    response: new Response(),
  }));
  patch.mockResolvedValue({ data: { ...application, version: 2 }, response: new Response() });
});

it("saves two PA and QA selections by identity and does not resend untouched role fields", async () => {
  get.mockImplementation((path: string) => Promise.resolve({ data: path.endsWith("/people-options")
    ? { count: 2, items: [{ id: 77, label: "同名人员 · E077" }, { id: 78, label: "同名人员 · E078" }] }
    : path.includes("/options/") ? { count: 1, items: [{ id: 5, label: "来源客户" }] }
      : { ...application, snapshot: { ...application.snapshot, pa_ids: [], qa_lead_ids: [], deputy_pm_id: 9, deputy_pm: "既有代理" } }, response: new Response() }));
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  await screen.findByRole("button", { name: "保存草稿" });
  for (const label of ["PA", "QA 负责人"]) {
    const input = screen.getByRole("combobox", { name: label });
    fireEvent.mouseDown(input);
    const dropdown = await waitFor(() => {
      const popup = document.getElementById(input.getAttribute("aria-controls") ?? "")?.closest(".ant-select-dropdown");
      expect(popup).toBeInTheDocument();
      return popup as HTMLElement;
    });
    for (const option of ["同名人员 · E077", "同名人员 · E078"])
      fireEvent.click(await within(dropdown).findByText(option, { selector: ".ant-select-item-option-content" }));
    fireEvent.keyDown(input, { key: "Escape", keyCode: 27 });
  }
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(patch).toHaveBeenCalled());
  expect(patch.mock.calls[0][1].body).toMatchObject({ pa_ids: [77, 78], qa_lead_ids: [77, 78], version: 1 });
  expect(patch.mock.calls[0][1].body).not.toHaveProperty("deputy_pm_id");
  expect(patch.mock.calls[0][1].body).not.toHaveProperty("pa_id");
});

it("keeps unbound historical PA text on unrelated saves even when the read projection supplies empty arrays", async () => {
  get.mockImplementation((path: string) => Promise.resolve({ data: path.includes("options") ? { count: 0, items: [] }
    : { ...application, snapshot: { ...application.snapshot, pa_ids: [], pa_people: [], pa: "历史PA文本", qa_lead_ids: [], qa_lead_people: [] } }, response: new Response() }));
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  fireEvent.change(await screen.findByRole("textbox", { name: "终端" }), { target: { value: "新终端" } });
  expect(screen.getByText(/历史记录：历史PA文本/)).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(patch).toHaveBeenCalled());
  expect(patch.mock.calls[0][1].body).not.toHaveProperty("pa_ids");
  expect(patch.mock.calls[0][1].body).not.toHaveProperty("qa_lead_ids");
});

it("offers only direct confirmation when the shared-entry draft has current PMO authority", async () => {
  get.mockImplementation((path: string) => Promise.resolve({ data: path.includes("/options/") ? { count: 0, items: [] } : { ...application, can_submit: false, can_direct_initiate: true }, response: new Response() }));
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  expect(await screen.findByRole("button", { name: "确认立项" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "提交审核" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "撤回申请" })).toBeInTheDocument();
});

it("shows copied fields and saves an incomplete draft without changing system fields", async () => {
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  expect(await screen.findByDisplayValue("来源需求")).toBeInTheDocument();
  expect(screen.getByText("申请 #9 · 来源需求 REQ-2026-0031")).toBeVisible();
  expect(screen.getByText("REQ-2026-0031")).toBeVisible();
  expect(screen.queryByLabelText("风险等级")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("创建用途")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("主项目名称")).not.toBeInTheDocument();
  for (const name of ["PA", "QA 负责人", "代理 PM", "带教 PM"]) {
    expect(screen.getByRole("combobox", { name })).toBeInTheDocument();
  }
  expect(screen.queryByRole("button", { name: "刷新申请" })).not.toBeInTheDocument();
  expect(screen.getByText("草稿").closest(".erp-value-tag")).not.toBeNull();
  expect(screen.getByDisplayValue("标注")).toBeInTheDocument();
  expect(screen.getByText("张 PM")).toBeInTheDocument();
  expect(screen.getAllByText("立项后自动生成")).toHaveLength(2);

  fireEvent.change(screen.getByRole("textbox", { name: "项目名称" }), { target: { value: "申请项目" } });
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/{application_id}",
    expect.objectContaining({
      body: expect.objectContaining({ project_name: "申请项目", customer_id: 5, version: 1 }),
    }),
  ));
  expect(post).not.toHaveBeenCalled();
  expect(patch.mock.calls[0][1].body).not.toHaveProperty("risk_level");
  expect(patch.mock.calls[0][1].body).not.toHaveProperty("main_project_name");
});

it("does not substitute an internal reference for a missing requirement code", async () => {
  get.mockResolvedValue({ data: { ...application, can_edit: false, requirement_code: null }, response: new Response() });
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  expect(await screen.findByText("申请 #9 · 来源需求 —")).toBeVisible();
  expect(screen.getByText("来源需求编号").closest("th")?.nextElementSibling).toHaveTextContent(/^—$/);
});

it("returns from the application detail to the three-stage application page", async () => {
  const navigate = vi.fn();
  render(<ApplicationDetail id={9} navigate={navigate} />);

  fireEvent.click(await screen.findByRole("button", { name: "返回立项申请" }));

  expect(navigate).toHaveBeenCalledWith("/applications");
});

it("keeps the PMO initiator distinct while saving the selected PM with ordinary fields", async () => {
  const pmo = { ...application, initiation_entry: "PMO", initiator_id: 8, initiator_name: "发起PMO", can_assign_pm: true, can_submit: false };
  get.mockImplementation((path: string) => Promise.resolve({ data: path.endsWith("/pm-options") ? { count: 1, items: [{ id: 42, label: "另一PM · E42" }] } : path.includes("/options/") || path.endsWith("people-options") ? { count: 0, items: [] } : pmo, response: new Response() }));
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  expect(await screen.findByText("发起PMO")).toBeInTheDocument();
  expect(screen.queryByLabelText("主项目名称")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "提交审核" })).not.toBeInTheDocument();
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "项目 PM" }));
  fireEvent.click(await screen.findByText("另一PM · E42"));
  fireEvent.change(screen.getByRole("textbox", { name: "项目名称" }), { target: { value: "PMO更新名称" } });
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ body: expect.objectContaining({ pm_id: 42, project_name: "PMO更新名称", version: 1 }) })));
});

it("does not offer or send a PM assignment for the ordinary PM application", async () => {
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  await screen.findByRole("textbox", { name: "项目名称" });
  expect(screen.queryByRole("combobox", { name: "项目 PM" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
  expect(patch.mock.calls[0][1].body).not.toHaveProperty("pm_id");
});

it.each(["SUBMITTED", "APPROVED"])("keeps the PM readonly for a %s PMO application", async status => {
  get.mockResolvedValue({ data: { ...application, status, can_edit: false, can_assign_pm: false, initiation_entry: "PMO", initiator_id: 8, initiator_name: "发起PMO" }, response: new Response() });
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  expect(await screen.findByText("发起PMO")).toBeInTheDocument();
  expect(screen.getByText("张 PM")).toBeInTheDocument();
  expect(screen.queryByRole("combobox", { name: "项目 PM" })).not.toBeInTheDocument();
});

it("does not directly initiate when the saved PMO draft loses direct authority", async () => {
  const pmo = { ...application, initiation_entry: "PMO", can_assign_pm: true, can_submit: false, can_direct_initiate: true, snapshot: { ...application.snapshot, start_date: "2026-10-01" } };
  get.mockImplementation((path: string) => Promise.resolve({ data: path.includes("/options/") || path.endsWith("-options") ? { count: 0, items: [] } : pmo, response: new Response() }));
  patch.mockResolvedValue({ data: { ...pmo, version: 2, can_direct_initiate: false }, response: new Response() });
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "确认立项" }));
  fireEvent.click(screen.getAllByRole("button", { name: "确认立项" })[1]);
  await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
  await waitFor(() => expect(get.mock.calls.filter(([path]) => path.endsWith("/applications/{application_id}"))).toHaveLength(2));
  expect(post).not.toHaveBeenCalled();
});

it("does not save or submit after permission changes during form validation", async () => {
  get.mockImplementation((path: string) => Promise.resolve({ data: path.includes("/options/") || path.endsWith("-options") ? { count: 0, items: [] } : { ...application, snapshot: { ...application.snapshot, start_date: "2026-10-01" } }, response: new Response() }));
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  const submit = await screen.findByRole("button", { name: "提交审核" });
  get.mockResolvedValue({ response: new Response(null, { status: 403 }) });
  fireEvent.click(submit);
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByRole("textbox", { name: "项目名称" })).not.toBeInTheDocument());
  await act(async () => { await Promise.resolve(); });
  expect(patch).not.toHaveBeenCalled();
  expect(post).not.toHaveBeenCalled();
});

it("opens the start-date calendar from the field body and saves a date-only string", async () => {
  get.mockImplementation((path: string) => Promise.resolve({
    data: path.includes("/options/")
      ? { count: 1, items: [{ id: 5, label: "C5 · 来源客户" }] }
      : { ...application, snapshot: { ...application.snapshot, start_date: "2026-10-01" } },
    response: new Response(),
  }));
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  const input = await screen.findByLabelText("起始日期");
  expect(input).toHaveValue("2026-10-01");
  fireEvent.click(input.closest(".ant-picker") ?? input);
  // jsdom has no popup geometry; real visibility is covered by Playwright.
  expect(await screen.findByText("今天")).toBeInTheDocument();
  fireEvent.click(screen.getByTitle("2026-10-20"));
  expect(input).toHaveValue("2026-10-20");
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/{application_id}",
    expect.objectContaining({ body: expect.objectContaining({ start_date: "2026-10-20" }) }),
  ));
  expect(post).not.toHaveBeenCalled();
});

it("clears a selected start date as null and still requires it for submission", async () => {
  get.mockImplementation((path: string) => Promise.resolve({
    data: path.includes("/options/")
      ? { count: 1, items: [{ id: 5, label: "C5 · 来源客户" }] }
      : { ...application, snapshot: { ...application.snapshot, start_date: "2026-10-01" } },
    response: new Response(),
  }));
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  const input = await screen.findByLabelText("起始日期");
  const clear = within(input.closest(".ant-picker")!).getByRole("button", { name: /清除|Clear/ });
  fireEvent.mouseDown(clear);
  fireEvent.click(clear);
  fireEvent.click(screen.getByRole("button", { name: "提交审核" }));
  expect(await screen.findByText("请选择起始日期")).toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/{application_id}",
    expect.objectContaining({ body: expect.objectContaining({ start_date: null }) }),
  ));
});

it("does not open a calendar or permit date edits on a noneditable application", async () => {
  get.mockResolvedValue({ data: {
    ...application, can_edit: false, can_submit: false,
    snapshot: { ...application.snapshot, start_date: "2026-10-01" },
  }, response: new Response() });
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  const input = await screen.findByLabelText("起始日期");
  expect(input).toBeDisabled();
  expect(input).toHaveValue("2026-10-01");
  fireEvent.click(input.closest(".ant-picker") ?? input);
  expect(screen.queryByText("今天")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "保存草稿" })).not.toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();
});

it("confirms force-only withdrawal of another initiator's application through the force route", async () => {
  get.mockResolvedValue({ data: { ...application, can_edit: false, can_submit: false, can_withdraw: false, can_force_withdraw: true, snapshot: { ...application.snapshot, pm_name: "其他发起人" } }, response: new Response() });
  post.mockResolvedValue({ data: { ...application, status: "WITHDRAWN", version: 2 }, response: new Response() });
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "强制撤回申请" }));
  expect(screen.getByText("其他发起人")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "撤回申请" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "确认撤回" })).toBeDisabled();
  fireEvent.change(screen.getByRole("textbox", { name: "强制撤回原因" }), { target: { value: "  需求调整  " } });
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "确认撤回" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/{application_id}/force-withdraw",
    { params: { path: { application_id: 9 } }, body: { version: 1, reason: "需求调整" } },
  ));
  expect(post).toHaveBeenCalledTimes(1);
});

it("keeps ordinary withdrawal on the own-application route", async () => {
  get.mockResolvedValue({ data: { ...application, flow_revision: 7 }, response: new Response() });
  post.mockResolvedValue({ data: { ...application, status: "WITHDRAWN", version: 2 }, response: new Response() });
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "撤回申请" }));
  expect(screen.getByRole("dialog", { name: "撤回申请" })).toBeInTheDocument();
  expect(screen.getByText(/需求恢复可承接，已过截止时间则下架/)).toBeInTheDocument();
  expect(screen.queryByText(/承接关系保留/)).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "确认撤回" })).toBeDisabled();
  fireEvent.change(screen.getByRole("textbox", { name: "撤回原因" }), { target: { value: "   " } });
  expect(screen.getByRole("button", { name: "确认撤回" })).toBeDisabled();
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox", { name: "撤回原因" }), { target: { value: "  业务取消  " } });
  fireEvent.click(screen.getByRole("button", { name: "确认撤回" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/{application_id}/withdraw",
    { params: { path: { application_id: 9 } }, body: { version: 1, reason: "业务取消" } },
  ));
});

it("shows only ordinary withdrawal when own and administrative capabilities overlap", async () => {
  get.mockResolvedValue({ data: { ...application, can_force_withdraw: true }, response: new Response() });
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  expect(await screen.findByRole("button", { name: "撤回申请" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "强制撤回申请" })).not.toBeInTheDocument();
});

it("clears the ordinary withdrawal reason after cancellation and closes confirmation after permission revocation", async () => {
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "撤回申请" }));
  fireEvent.change(screen.getByRole("textbox", { name: "撤回原因" }), { target: { value: "未提交原因" } });
  fireEvent.click(screen.getByRole("button", { name: "取消撤回" }));
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "撤回申请" }));
  expect(screen.getByRole("textbox", { name: "撤回原因" })).toHaveValue("");
  fireEvent.change(screen.getByRole("textbox", { name: "撤回原因" }), { target: { value: "业务取消" } });
  get.mockResolvedValue({ data: { ...application, can_withdraw: false }, response: new Response() });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByRole("button", { name: "确认撤回" })).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});

it("clears an open force confirmation when refreshed capability is revoked", async () => {
  const forceOnly = { ...application, can_edit: false, can_submit: false, can_withdraw: false, can_force_withdraw: true };
  get.mockResolvedValue({ data: forceOnly, response: new Response() });
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "强制撤回申请" }));
  fireEvent.change(screen.getByRole("textbox", { name: "强制撤回原因" }), { target: { value: "需求调整" } });
  get.mockResolvedValue({ data: { ...forceOnly, can_force_withdraw: false }, response: new Response() });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await screen.findByRole("button", { name: "返回立项申请" });
  expect(screen.queryByRole("button", { name: "确认撤回" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("saves the current form before submitting its new version", async () => {
  get.mockImplementation((path: string) => Promise.resolve({
    data: path.includes("/options/")
      ? { count: 1, items: [{ id: 5, label: "C5 · 来源客户" }] }
      : { ...application, snapshot: {
        ...application.snapshot,
        start_date: "2026-10-01",
        risk_level: "低",
        purpose: "试标",
      } },
    response: new Response(),
  }));
  post.mockResolvedValue({ data: { ...application, status: "SUBMITTED", version: 3 }, response: new Response() });
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  await screen.findByDisplayValue("来源需求");
  fireEvent.change(screen.getByRole("textbox", { name: "项目名称" }), { target: { value: "最终项目" } });
  fireEvent.click(screen.getByRole("button", { name: "提交审核" }));

  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/{application_id}/submit",
    expect.objectContaining({ body: { version: 2 } }),
  ));
  expect(patch).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/{application_id}",
    expect.objectContaining({ body: expect.objectContaining({ project_name: "最终项目", version: 1 }) }),
  );
});

it.each([false, true])("keeps the failure through refresh and retries with the latest draft version (direct=%s)", async direct => {
  let draft = { ...application, can_direct_initiate: direct, can_submit: !direct, snapshot: { ...application.snapshot, start_date: "2026-10-01" } };
  get.mockImplementation(async (path: string) => ({
    data: path.includes("options") ? { count: 0, items: [] } : draft, response: new Response(),
  }));
  patch.mockImplementation(async () => {
    draft = { ...draft, version: draft.version + 1 };
    return { data: draft, response: new Response() };
  });
  post.mockRejectedValueOnce(new Error("项目名称重复")).mockResolvedValue({ data: application, response: new Response() });
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  const name = direct ? "确认立项" : "提交审核";
  const submit = (button: HTMLElement) => {
    fireEvent.click(button);
    if (direct) fireEvent.click(screen.getAllByRole("button", { name })[1]);
  };
  submit(await screen.findByRole("button", { name }));
  const reads = () => get.mock.calls.filter(([path]) => path.endsWith("/applications/{application_id}"));
  await waitFor(() => expect(reads()).toHaveLength(2));
  const retry = await screen.findByRole("button", { name });
  expect(screen.getByText(direct ? /草稿已保存.*直接立项失败.*项目名称重复/ : /草稿已保存.*提交失败.*项目名称重复/)).toBeVisible();
  submit(retry);
  await waitFor(() => expect(reads()).toHaveLength(3));
  expect(patch.mock.calls.map(([, request]) => request.body.version)).toEqual([1, 2]);
  expect(post.mock.calls.map(([, request]) => request.body.version)).toEqual([2, 3]);
  await screen.findByRole("button", { name: "保存草稿" });
  expect(screen.queryByText(/项目名称重复/)).not.toBeInTheDocument();
});

it("clears the application on submission denial instead of reloading protected draft data", async () => {
  get.mockResolvedValue({ data: { ...application, snapshot: { ...application.snapshot, start_date: "2026-10-01" } }, response: new Response() });
  post.mockResolvedValue({ error: { detail: "操作权限已撤回" }, response: new Response(null, { status: 403 }) });
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "提交审核" }));
  expect(await screen.findByText("当前无权访问或记录不存在，已清除页面资料。")).toBeVisible();
  expect(screen.queryByText(/草稿已保存/)).not.toBeInTheDocument();
  expect(screen.queryByDisplayValue("来源需求")).not.toBeInTheDocument();
  expect(get.mock.calls.filter(([path]) => path.endsWith("/applications/{application_id}"))).toHaveLength(1);
});

it("reports a failed draft save without claiming it was saved or attempting submission", async () => {
  get.mockResolvedValue({ data: { ...application, snapshot: { ...application.snapshot, start_date: "2026-10-01" } }, response: new Response() });
  patch.mockRejectedValue(new Error("草稿版本冲突"));
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "提交审核" }));
  expect(await screen.findByText("草稿版本冲突")).toBeVisible();
  expect(screen.queryByText(/草稿已保存/)).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it.each([false, true])("requires all four mandatory fields before submitting (direct=%s)", async direct => {
  get.mockResolvedValue({ data: { ...application, can_direct_initiate: direct, snapshot: { project_name: "", task_type: "", customer_id: null, start_date: null } }, response: new Response() });
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: direct ? "确认立项" : "提交审核" }));
  if (direct) fireEvent.click(screen.getAllByRole("button", { name: "确认立项" }).at(-1)!);
  for (const message of ["请填写项目名称", "请选择客户", "请填写任务类型", "请选择起始日期"])
    expect(await screen.findByText(message)).toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();
  expect(post).not.toHaveBeenCalled();
});

it("validates and saves incomplete granular drafts before asking the server for submission capabilities", async () => {
  let saved = false;
  get.mockImplementation((path: string) => Promise.resolve({ data: path.includes("options")
    ? { count: 0, items: [] }
    : { ...application, can_submit: saved, snapshot: { ...application.snapshot, start_date: saved ? "2026-10-13" : null } }, response: new Response() }));
  patch.mockImplementation(() => { saved = true; return Promise.resolve({ data: { ...application, version: 2 }, response: new Response() }); });
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "保存并继续" }));
  expect(await screen.findByText("请选择起始日期")).toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("起始日期"), { target: { value: "2026-10-13" } });
  fireEvent.keyDown(screen.getByLabelText("起始日期"), { key: "Enter", code: "Enter" });
  fireEvent.blur(screen.getByLabelText("起始日期"));
  fireEvent.click(screen.getByRole("button", { name: "保存并继续" }));
  expect(await screen.findByRole("button", { name: "提交审核" })).toBeInTheDocument();
  expect(patch).toHaveBeenCalledExactlyOnceWith("/api/v1/annotation-projects/applications/{application_id}", expect.objectContaining({ body: expect.objectContaining({ start_date: "2026-10-13", version: 1 }) }));
  expect(post).not.toHaveBeenCalled();
});

it("submits when risk level, purpose and security level are left blank", async () => {
  get.mockImplementation((path: string) => Promise.resolve({
    data: path.includes("/options/")
      ? { count: 1, items: [{ id: 5, label: "C5 · 来源客户" }] }
      : { ...application, snapshot: { ...application.snapshot, security_level: "", start_date: "2026-10-01" } },
    response: new Response(),
  }));
  post.mockResolvedValue({ data: { ...application, status: "SUBMITTED", version: 3 }, response: new Response() });

  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  await screen.findByDisplayValue("来源需求");
  fireEvent.click(screen.getByRole("button", { name: "提交审核" }));

  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/{application_id}/submit",
    expect.objectContaining({ body: { version: 2 } }),
  ));
});

it("requires confirmation before direct initiation and uses the saved version", async () => {
  patch.mockResolvedValue({ data: { ...application, version: 2, can_direct_initiate: true }, response: new Response() });
  get.mockImplementation((path: string) => Promise.resolve({ data: path.includes("/options/") ? { count: 1, items: [{ id: 5, label: "来源客户" }] } : { ...application, can_direct_initiate: true, snapshot: { ...application.snapshot, start_date: "2026-10-01" } }, response: new Response() }));
  post.mockResolvedValue({ data: { ...application, status: "APPROVED", version: 3 }, response: new Response() });
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "确认立项" }));
  expect(await screen.findByText("确认直接立项？")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(screen.getAllByRole("button", { name: "确认立项" })[1]);
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/applications/{application_id}/direct-initiate", expect.objectContaining({ body: { version: 2 } })));
});

it("shows only the eligible submitted conversion and todo link without inline review", async () => {
  get.mockResolvedValue({ data: { ...application, status: "SUBMITTED", can_edit: false, can_submit: false, can_convert_to_direct: true, can_review: true, can_approve: true, can_return: true, todo_id: 7 }, response: new Response() });
  const navigate = vi.fn();
  render(<ApplicationDetail id={9} navigate={navigate} />);
  expect(await screen.findByRole("button", { name: "转为直接立项" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "保存草稿" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "通过并立项" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "前往待办处理" }));
  expect(navigate).toHaveBeenCalledWith("/todos/7");
});

it("explains revision seven release and expiry on withdrawal", async () => {
  get.mockResolvedValue({ data: { ...application, flow_revision: 7 }, response: new Response() });
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "撤回申请" }));
  expect(screen.getByText(/需求恢复可承接/)).toBeInTheDocument();
  expect(screen.getByText(/已过截止时间则下架/)).toBeInTheDocument();
  expect(screen.queryByText(/承接关系保留/)).not.toBeInTheDocument();
});
