import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ApplicationDetail } from "./ApplicationDetail";
import { ApplicationList } from "./ApplicationList";
import { applicationFixture, legacyCapabilities, projectFixture } from "../../test/fixtures";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";
import { SubprojectApplication, SubprojectCreate } from "./SubprojectApplication";
import { ProjectDetail } from "./ProjectDetail";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const preview = { parent_id: 20, default_pm_id: 1, parent_version: 3, inheritance_token: "saved-token", snapshot: { main_project_name: "其他 PM 的主项目", customer_id: 2, customer_name: "继承客户", task_type: "标注", start_date: "2026-10-01", pa_ids: [11], pa_people: [{ id: 11, name: "合成 PA", employee_no: "E011" }], pa: "合成 PA", pm_name: "父项目 PM", unit_price: "999" } };
const child = { ...applicationFixture, id: 9, requirement_id: null, project_type: "SUBPROJECT" as const, parent_id: 20, parent_name: "其他 PM 的主项目", parent_version: 3, entry_source: "CREATE" as const, entry_parent_id: null, inheritance_snapshot: { snapshot: preview.snapshot, inheritance_token: "saved-token" }, quotation: null, can_edit: true, can_submit: true, snapshot: { ...preview.snapshot, project_name: "已填子项目", pm_name: "本人 PM" } };
const ok = (data: unknown) => ({ data, response: new Response() });
it("uses direct confirmation for a PMO child and retries with the saved version and key", async () => {
  const pmoChild = { ...child, initiation_entry: "PMO" as const, initiator_id: 5, initiator_name: "发起PMO", can_assign_pm: true, can_submit: false, can_direct_initiate: true, quotation: { currency: "CNY" as const, pricing_method: "计件" as const, unit_price: "0.25" } };
  get.mockImplementation((path: string) => Promise.resolve(ok(path.includes("/inheritance") ? preview : { count: 0, items: [] })));
  post.mockImplementation((path: string) => path.endsWith("/direct-initiate") ? Promise.reject(new Error("确认响应丢失")) : Promise.resolve(ok({ ...pmoChild, version: 2 })));
  render(<SubprojectApplication application={pmoChild} navigate={vi.fn()} deny={vi.fn()} />);
  expect(screen.queryByRole("button", { name: "发起立项申请" })).not.toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: "发起人" })).toHaveValue("发起PMO");
  expect(screen.getByRole("combobox", { name: "QA 负责人" })).toBeInTheDocument();
  await waitFor(() => expect(screen.getByRole("button", { name: "确认立项并生效报价" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "确认立项并生效报价" }));
  await screen.findByText("确认响应丢失");
  fireEvent.click(screen.getByRole("button", { name: "确认立项并生效报价" }));
  await waitFor(() => expect(post.mock.calls.filter(([path]) => path.endsWith("/direct-initiate"))).toHaveLength(2));
  const actions = post.mock.calls.filter(([path]) => path.endsWith("/direct-initiate"));
  expect(actions[0][1].body).toEqual(actions[1][1].body);
  expect(actions[0][1].body.version).toBe(2);
  expect(post.mock.calls.filter(([path]) => path.endsWith("/subprojects/applications"))).toHaveLength(1);
});
it("displays the current associated parent name separately from the saved reference", async () => {
  render(<SubprojectApplication application={{ ...child, can_edit: false, status: "SUBMITTED", parent_name: "关联主项目的新名称" }} navigate={vi.fn()} deny={vi.fn()} />);
  expect(screen.getByRole("textbox", { name: "固定主项目" })).toHaveValue("关联主项目的新名称");
  expect(post).not.toHaveBeenCalled();
});

beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/capabilities") ? { ...legacyCapabilities, person_id: 1, operations: { "annotation.create_subproject": true, "annotation.assign_application_pm": true } } : path.includes("/inheritance") ? preview : path.includes("/field-options/") ? { count: 0, items: [] } : path.includes("parent-options") ? { count: 1, items: [{ id: 20, project_code: "MAIN", project_name: "其他 PM 的主项目", pm_name: "父项目 PM", customer_name: "继承客户" }] } : path.endsWith("/applications/summary") ? { visible: 0, pending: 0, my_drafts: 0, my_returned: 0 } : path.endsWith("/candidates") ? { count: 0, items: [], can_claim: true } : child)));
  post.mockResolvedValue(ok({ ...child, version: 2 }));
});

it("refreshes a cached parent option label when live inheritance reports a new name", async () => {
  const original = get.getMockImplementation()!;
  let finishInheritance!: (value: unknown) => void;
  let renamed = false;
  get.mockImplementation((path: string, ...args: unknown[]) => path.includes("/inheritance")
    ? new Promise(resolve => { finishInheritance = resolve; })
    : path.includes("parent-options") ? Promise.resolve(ok({ count: 1, items: [{ id: 20, project_code: "MAIN", project_name: renamed ? "主项目新名称" : "其他 PM 的主项目", pm_name: "父项目 PM" }] }))
      : original(path, ...args));
  render(<SubprojectApplication application={child} navigate={vi.fn()} deny={vi.fn()} />);
  expect(await screen.findByText("MAIN · 其他 PM 的主项目 · 父项目 PM")).toBeInTheDocument();
  renamed = true;
  await act(async () => finishInheritance(ok({ ...preview, inheritance_token: "renamed-token", snapshot: { ...preview.snapshot, main_project_name: "主项目新名称" } })));
  expect(await screen.findByText("MAIN · 主项目新名称 · 父项目 PM")).toBeInTheDocument();
  expect(screen.queryByText("MAIN · 其他 PM 的主项目 · 父项目 PM")).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
it("prefills editable fields once and saves a cleared role without restoring parent values", async () => {
  const data = { ...preview, snapshot: { ...preview.snapshot, customer_id: 2, terminal: "主项目终端", pa_ids: [11], start_date: "2026-10-01" } };
  let finishInheritance!: (value: unknown) => void;
  get.mockImplementation((path: string) => path.includes("/inheritance")
    ? new Promise(resolve => { finishInheritance = resolve; })
    : Promise.resolve(ok(path.endsWith("/capabilities") ? { ...legacyCapabilities, operations: { "annotation.create_subproject": true, "annotation.assign_application_pm": true } } : { count: 0, items: [] })));
  await act(async () => { render(<SubprojectCreate parentId={20} navigate={vi.fn()} />); });
  expect(screen.getByRole("textbox", { name: "固定主项目" })).toHaveValue("加载中…");
  // Resolve the actual HTTP boundary and flush its Form hydration explicitly.
  await act(async () => finishInheritance(ok(data)));
  expect(screen.getByRole("textbox", { name: "终端" })).toHaveValue("主项目终端");
  expect(screen.getByRole("combobox", { name: "PA" })).toBeEnabled();
  fireEvent.change(screen.getByRole("textbox", { name: "终端" }), { target: { value: "子项目终端" } });
  await fillNewChild();
  const role = screen.getByRole("combobox", { name: "PA" }).closest(".ant-select")!;
  fireEvent.click(role.querySelector(".ant-select-clear")!);
  fireEvent.click(screen.getByRole("button", { name: "提交立项及报价" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ body: expect.objectContaining({ project_fields: expect.objectContaining({ customer_id: 2, company_id: null, customer_poc_ids: [], customer_pm_ids: [], resource_bp_ids: [], terminal: "子项目终端", pa_ids: [] }) }) })));
});

it("shows the saved child business values instead of overwriting them from the parent", async () => {
  const saved = { ...child, snapshot: { ...preview.snapshot, customer_id: 2, project_name: "已填子项目", terminal: "已保存终端", pa_ids: [] } };
  render(<SubprojectApplication application={saved} navigate={vi.fn()} deny={vi.fn()} />);
  expect(await screen.findByRole("textbox", { name: "终端" })).toHaveValue("已保存终端");
  expect(screen.getByRole("combobox", { name: "PA" })).toHaveValue("");
});

it("does not erase unbound historical role text when saving an unrelated field", async () => {
  render(<SubprojectApplication application={{ ...child, snapshot: { ...child.snapshot, pa_ids: [], pa: "历史PA文本" } }} navigate={vi.fn()} deny={vi.fn()} />);
  await waitFor(() => expect(screen.getByRole("button", { name: "发起立项申请" })).toBeEnabled());
  await fillQuote();
  fireEvent.change(screen.getByRole("textbox", { name: "终端" }), { target: { value: "仅修改终端" } });
  fireEvent.click(screen.getByRole("button", { name: "发起立项申请" }));
  await waitFor(() => expect(post).toHaveBeenCalled());
  expect(post.mock.calls[0][1].body.project_fields).not.toHaveProperty("pa_ids");
});

it("keeps persisted quote confirmation required after returning to the original customer and reopening", async () => {
  render(<SubprojectApplication application={{ ...child, requires_quotation_confirmation: true, quotation_customer_id: null, quotation: { pricing_method: "计件", currency: "CNY", unit_price: "2" } }} navigate={vi.fn()} deny={vi.fn()} />);
  const confirmation = await screen.findByRole("checkbox", { name: "已确认此报价适用于当前选择的客户" });
  expect(confirmation).not.toBeChecked();
  await waitFor(() => expect(screen.getByRole("button", { name: "发起立项申请" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "发起立项申请" }));
  expect(await screen.findByText("请确认子项目报价适用于当前客户")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(confirmation);
  fireEvent.click(screen.getByRole("button", { name: "发起立项申请" }));
  await waitFor(() => expect(post).toHaveBeenCalled());
  expect(post.mock.calls[0][1].body.quotation_customer_id).toBe(2);
});
it("edits saved business fields without implicitly inheriting the parent quote", async () => {
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  expect(await screen.findByRole("textbox", { name: "子项目名称" })).toHaveValue("已填子项目");
  expect(screen.getByText("继承客户")).toBeInTheDocument();
  expect(screen.getByRole("combobox", { name: "PA" })).toBeInTheDocument();
  expect(screen.getByLabelText("起始日期")).toHaveValue("2026-10-01");
  expect(screen.getByRole("textbox", { name: "单价（CNY）" })).toHaveValue("");
  await fillQuote();
  await waitFor(() => expect(screen.getByRole("button", { name: "发起立项申请" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "发起立项申请" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/subprojects/applications", expect.objectContaining({ body: expect.objectContaining({ application_id: 9, parent_id: 20, inheritance_token: "saved-token", project_name: "已填子项目", quotation: { currency: "CNY", pricing_method: "计件", unit_price: "1.25" } }) })));
});
it("retains input on conflict and refreshes saved inheritance only by explicit action", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.includes("/inheritance") ? { ...preview, inheritance_token: "new-token", snapshot: { ...preview.snapshot, customer_name: "更新客户" } } : path.includes("parent-options") || path.includes("/field-options/") ? { count: 0, items: [] } : child)));
  post.mockResolvedValue({ error: { detail: "主项目已变更" }, response: new Response(null, { status: 409 }) });
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  const name = await screen.findByRole("textbox", { name: "子项目名称" });
  fireEvent.change(name, { target: { value: "保留输入" } });
  expect(await screen.findByText(/主项目资料已变更/)).toBeInTheDocument();
  expect(screen.queryByText("更新客户")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "刷新继承资料" }));
  expect(screen.getByText("继承客户")).toBeInTheDocument();
  expect(name).toHaveValue("保留输入");
  await fillQuote();
  fireEvent.click(screen.getByRole("button", { name: "发起立项申请" }));
  expect(await screen.findByText(/主项目已变更/)).toBeInTheDocument();
  expect(name).toHaveValue("保留输入");
});
it("requires a new positive quote for submission and blocks duplicate operation clicks", async () => {
  const original = get.getMockImplementation()!;
  let finishInheritance!: (data: unknown) => void;
  get.mockImplementation((path: string, ...args: unknown[]) => path.includes("/inheritance")
    ? new Promise(resolve => { finishInheritance = resolve; }) : original(path, ...args));
  let finish!: (data: unknown) => void;
  post.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  await screen.findByRole("textbox", { name: "子项目名称" });
  const submit = screen.getByRole("button", { name: "发起立项申请" });
  expect(submit).toBeDisabled();
  await act(async () => finishInheritance(ok(preview)));
  await waitFor(() => expect(submit).toBeEnabled());
  fireEvent.click(submit);
  expect(await screen.findByText("请选择计价方式")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  await fillQuote();
  fireEvent.change(screen.getByRole("textbox", { name: "单价（CNY）" }), { target: { value: "0" } });
  fireEvent.click(submit); fireEvent.click(submit);
  expect(await screen.findByText("请填写正数单价，最多 12 位整数、6 位小数")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox", { name: "单价（CNY）" }), { target: { value: "1.25" } });
  const button = screen.getByRole("button", { name: "发起立项申请" });
  fireEvent.click(button); fireEvent.click(button);
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  await act(async () => finish(ok({ ...child, version: 2 })));
});
it("clears the child form when application access is revoked and ignores the old response", async () => {
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  await screen.findByRole("textbox", { name: "子项目名称" });
  get.mockResolvedValue({ response: new Response(null, { status: 403 }) });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByRole("textbox", { name: "子项目名称" })).not.toBeInTheDocument());
});
it("offers child creation independently of ordinary requirement claiming", async () => {
  const navigate = vi.fn();
  render(<ApplicationList navigate={navigate} canClaim={false} canCreateSubproject />);
  fireEvent.click(screen.getByRole("button", { name: "子项目立项" }));
  expect(navigate).toHaveBeenCalledWith("/applications/subprojects/new");
});

it("fixes the project-detail parent while collecting an independent child name and price", async () => {
  render(<SubprojectCreate parentId={20} navigate={vi.fn()} />);
  await waitFor(() => expect(screen.getByRole("textbox", { name: "固定主项目" })).toHaveValue("其他 PM 的主项目"), { timeout: 5000 });
  expect(screen.getByRole("textbox", { name: "固定主项目" })).toBeDisabled();
  await fillQuote();
  fireEvent.change(screen.getByRole("textbox", { name: "子项目名称" }), { target: { value: "固定父项目子项目" } });
  fireEvent.change(screen.getByRole("textbox", { name: "单价（CNY）" }), { target: { value: "0.123456" } });
  fireEvent.click(screen.getByRole("button", { name: "提交立项及报价" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/subprojects/applications"), expect.objectContaining({ body: expect.objectContaining({ parent_id: 20, entry_source: "PROJECT_DETAIL", entry_parent_id: 20, project_name: "固定父项目子项目", quotation: { currency: "CNY", pricing_method: "计件", unit_price: "0.123456" } }) })));
});

it("requires both server child and PMO assignment capabilities for the project-detail entry", async () => {
  get.mockResolvedValue(ok({ ...projectFixture, status: "OPERATING", pm_id: 1 }));
  const navigate = vi.fn();
  const capabilities = { ...legacyCapabilities, person_id: 1, operations: { "annotation.create_subproject": true, "annotation.assign_application_pm": true } };
  const view = render(<AppProviders><ProjectDetail id={1} manageAll={false} capabilities={capabilities} navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "更多操作" }));
  fireEvent.click(await screen.findByRole("menuitem", { name: "发起子项目立项" }));
  expect(navigate).toHaveBeenCalledWith("/applications/subprojects/new/parent/1");
  view.rerender(<AppProviders><ProjectDetail id={1} manageAll={false} capabilities={{ ...capabilities, operations: { "annotation.create_subproject": true } }} navigate={navigate} /></AppProviders>);
  await waitFor(() => expect(screen.queryByRole("menuitem", { name: "发起子项目立项" })).not.toBeInTheDocument());
  view.rerender(<AppProviders><ProjectDetail id={1} manageAll={false} capabilities={{ ...capabilities, operations: {} }} navigate={navigate} /></AppProviders>);
  await waitFor(() => expect(screen.queryByRole("menuitem", { name: "发起子项目立项" })).not.toBeInTheDocument());
});

it("keeps the source parent when a PMO starts a child from project detail", async () => {
  get.mockResolvedValue(ok({ ...projectFixture, status: "OPERATING", pm_id: 1 }));
  const navigate = vi.fn();
  render(<AppProviders><ProjectDetail id={1} manageAll={false} capabilities={{ ...legacyCapabilities, person_id: 1, operations: { "annotation.create_subproject": true, "annotation.assign_application_pm": true } }} navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "更多操作" }));
  fireEvent.click(await screen.findByRole("menuitem", { name: "发起子项目立项" }));
  expect(navigate).toHaveBeenCalledWith("/applications/subprojects/new/parent/1");
});

it("denies new creation when the server operation is absent", async () => {
  get.mockResolvedValue(ok({ ...legacyCapabilities, operations: {} }));
  render(<SubprojectCreate navigate={vi.fn()} />);
  expect(await screen.findByText("当前无权发起子项目立项")).toBeInTheDocument();
  expect(screen.queryByRole("textbox", { name: "子项目名称" })).not.toBeInTheDocument();
});

it("requires PMO assignment authority independently of child creation authority", async () => {
  get.mockResolvedValue(ok({ ...legacyCapabilities, operations: { "annotation.create_subproject": true } }));
  render(<SubprojectCreate pmo navigate={vi.fn()} />);
  expect(await screen.findByText("当前无权发起子项目立项")).toBeInTheDocument();
  expect(screen.queryByRole("combobox", { name: "项目 PM" })).not.toBeInTheDocument();
});

it.each([false, true])("requires an explicit PM for a new PMO child through either route (pmo=%s)", async pmo => {
  const original = get.getMockImplementation()!;
  get.mockImplementation((path: string, ...args: unknown[]) => path.endsWith("/capabilities") ? Promise.resolve(ok({ ...legacyCapabilities, operations: { "annotation.create_subproject": true, "annotation.assign_application_pm": true } })) : path.endsWith("/pm-options") ? Promise.resolve(ok({ count: 1, items: [{ id: 42, label: "指定PM · E42" }] })) : path.includes("/inheritance") ? Promise.resolve(ok({ ...preview, default_pm_id: null })) : original(path, ...args));
  render(<SubprojectCreate pmo={pmo} navigate={vi.fn()} />);
  fireEvent.mouseDown((await screen.findAllByRole("combobox"))[0]);
  fireEvent.click(await screen.findByText("MAIN · 其他 PM 的主项目 · 父项目 PM"));
  await waitFor(() => expect(screen.getByRole("button", { name: "提交立项及报价" })).toBeEnabled());
  expect(screen.getByRole("textbox", { name: "发起人" })).toHaveValue("当前 PMO（本人）");
  fireEvent.click(screen.getByRole("button", { name: "提交立项及报价" }));
  expect(await screen.findByText("请选择项目 PM")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  await fillNewChild();
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "项目 PM" }));
  fireEvent.click(await screen.findByText("指定PM · E42"));
  fireEvent.click(screen.getByRole("button", { name: /提交立项及报价/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/subprojects/applications", expect.objectContaining({ body: expect.objectContaining({ initiation_entry: "PMO", pm_id: 42, parent_id: 20, entry_source: "CREATE" }) })));
});

it("uses direct confirmation and PM selection for an existing PM-entry child with current PMO authority", async () => {
  const current = { ...child, can_assign_pm: true, can_submit: false, can_direct_initiate: true, quotation: { currency: "CNY" as const, pricing_method: "计件" as const, unit_price: "1.25" } };
  render(<SubprojectApplication application={current} navigate={vi.fn()} deny={vi.fn()} />);
  expect(screen.getByRole("combobox", { name: "项目 PM" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "发起立项申请" })).not.toBeInTheDocument();
  expect(await screen.findByRole("button", { name: "确认立项并生效报价" })).toBeInTheDocument();
});

it("offers direct conversion of a pending PMO child instead of submitting it again", async () => {
  render(<SubprojectApplication application={{ ...child, status: "SUBMITTED", can_edit: false, can_submit: false, can_convert_to_direct: true }} navigate={vi.fn()} deny={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "转为直接立项" }));
  fireEvent.click(screen.getByRole("button", { name: "确认转换" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/direct-initiate"), expect.objectContaining({ body: { version: child.version, idempotency_key: expect.any(String) } })));
});

it("does not confirm a PMO child after authority is revoked while saving", async () => {
  const pmoChild = { ...child, initiation_entry: "PMO", initiator_id: 8, initiator_name: "发起PMO", can_assign_pm: true, can_submit: false, can_direct_initiate: true, quotation: { currency: "CNY", pricing_method: "计件", unit_price: "0.25" } };
  const original = get.getMockImplementation()!;
  get.mockImplementation((path: string, ...args: unknown[]) => path.endsWith("/applications/{application_id}") ? Promise.resolve(ok(pmoChild)) : path.endsWith("/pm-options") ? Promise.resolve(ok({ count: 0, items: [] })) : original(path, ...args));
  let finish!: (value: unknown) => void;
  post.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  const confirm = await screen.findByRole("button", { name: "确认立项并生效报价" });
  await waitFor(() => expect(confirm).toBeEnabled(), { timeout: 5000 });
  fireEvent.click(confirm);
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  get.mockResolvedValue({ response: new Response(null, { status: 403 }) });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByRole("textbox", { name: "子项目名称" })).not.toBeInTheDocument());
  await act(async () => finish(ok({ ...pmoChild, version: 2 })));
  expect(post).toHaveBeenCalledTimes(1);
});

it("changes authorized parents without losing explicitly entered child name or quote", async () => {
  const original = get.getMockImplementation()!;
  get.mockImplementation((path: string, config: { params?: { path?: { parent_id?: number } } }) => path.includes("parent-options")
    ? Promise.resolve(ok({ count: 2, items: [{ id: 20, project_code: "MAIN", project_name: "原主项目", pm_name: "父PM" }, { id: 21, project_code: "OTHER", project_name: "另一个主项目", pm_name: "另一PM" }] }))
    : path.includes("/inheritance") && config.params?.path?.parent_id === 21 ? Promise.resolve(ok({ ...preview, parent_id: 21, parent_version: 4, inheritance_token: "other-token", snapshot: { ...preview.snapshot, customer_name: "另一个客户" } })) : original(path, config));
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  fireEvent.change(await screen.findByRole("textbox", { name: "子项目名称" }), { target: { value: "保留子名称" } });
  await fillQuote();
  fireEvent.change(screen.getByRole("textbox", { name: "单价（CNY）" }), { target: { value: "0.223456" } });
  fireEvent.mouseDown(screen.getAllByRole("combobox")[0]);
  fireEvent.click(await screen.findByText("OTHER · 另一个主项目 · 另一PM"));
  fireEvent.click(await screen.findByRole("button", { name: "确认更换" }));
  expect(await screen.findByText("另一个客户")).toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: "子项目名称" })).toHaveValue("保留子名称");
  expect(screen.getByRole("textbox", { name: "单价（CNY）" })).toHaveValue("0.223456");
  fireEvent.click(screen.getByRole("button", { name: "发起立项申请" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/subprojects/applications"), expect.objectContaining({ body: expect.objectContaining({ parent_id: 21, parent_version: 4, inheritance_token: "other-token", project_name: "保留子名称", quotation: { currency: "CNY", pricing_method: "计件", unit_price: "0.223456" } }) })));
});

it("retries a lost submit response with the saved version and same UUID without saving again", async () => {
  const original = get.getMockImplementation()!;
  get.mockImplementation(async (...args) => {
    const response = await original(...args);
    return response.data === child ? ok({ ...child, quotation: { currency: "CNY", pricing_method: "计件", unit_price: "0.125678" } }) : response;
  });
  post.mockImplementation((path: string) => path.endsWith("/submit") ? Promise.reject(new Error("提交响应丢失")) : Promise.resolve(ok({ ...child, version: 2 })));
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  const submitButton = await screen.findByRole("button", { name: "发起立项申请" });
  await waitFor(() => expect(submitButton).toBeEnabled());
  fireEvent.click(submitButton);
  await screen.findByText("提交响应丢失");
  await waitFor(() => expect(screen.getByRole("button", { name: /发起立项申请/ })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: /发起立项申请/ }));
  await waitFor(() => expect(post.mock.calls.filter(([path]) => path.endsWith("/submit"))).toHaveLength(2));
  const commands = post.mock.calls.filter(([path]) => path.endsWith("/submit"));
  expect(commands[0][1].body).toEqual(commands[1][1].body);
  expect(commands[0][1].body).toMatchObject({ version: 2, idempotency_key: expect.stringMatching(/^[0-9a-f]{32}$/) });
  expect(post.mock.calls.filter(([path]) => path.endsWith("/subprojects/applications"))).toHaveLength(1);
});

it.each([false, true])("retries from the persisted role baseline after save succeeds but submit fails (restore original=%s)", async restore => {
  const editable = { ...child, quotation: { currency: "CNY" as const, pricing_method: "计件" as const, unit_price: "0.125678" } };
  let stored = editable;
  let submits = 0;
  const original = get.getMockImplementation()!;
  get.mockImplementation((path: string, ...args: unknown[]) => path.includes("/field-options/")
    ? Promise.resolve(ok({ count: 2, items: [{ id: 11, label: "合成 PA · E011" }, { id: 12, label: "替代PA · E012" }] })) : original(path, ...args));
  post.mockImplementation((path: string, options: { body: { project_fields?: { pa_ids?: number[] } } }) => {
    if (path.endsWith("/submit")) {
      if (++submits === 1) return Promise.reject(new Error("提交暂不可用"));
      return Promise.resolve(ok({ ...stored, can_edit: false, can_submit: false, status: "SUBMITTED", version: stored.version + 1 }));
    }
    const ids = options.body.project_fields?.pa_ids;
    stored = { ...stored, version: stored.version + 1, snapshot: { ...stored.snapshot, ...(ids ? { pa_ids: ids, pa: ids.includes(12) ? "替代PA" : "合成 PA", pa_people: ids.map(id => ({ id, name: id === 12 ? "替代PA" : "合成 PA", employee_no: id === 12 ? "E012" : "E011" })) } : {}) } };
    return Promise.resolve(ok(stored));
  });
  render(<SubprojectApplication application={editable} navigate={vi.fn()} deny={vi.fn()} />);
  const replacePa = async (label: string) => {
    const input = screen.getByRole("combobox", { name: "PA" });
    fireEvent.click(input.closest(".ant-select")!.querySelector(".ant-select-clear")!);
    fireEvent.mouseDown(input);
    fireEvent.click(await screen.findByText(label, { selector: ".ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option-content" }));
    fireEvent.keyDown(input, { key: "Escape", keyCode: 27 });
  };
  await waitFor(() => expect(screen.getByRole("button", { name: "发起立项申请" })).toBeEnabled());
  await replacePa("替代PA · E012");
  fireEvent.click(screen.getByRole("button", { name: "发起立项申请" }));
  await screen.findByText("提交暂不可用");
  if (restore) await replacePa("合成 PA · E011");
  fireEvent.click(screen.getByRole("button", { name: "发起立项申请" }));
  await waitFor(() => expect(submits).toBe(2));
  const saves = post.mock.calls.filter(([path]) => path.endsWith("/subprojects/applications"));
  expect(saves).toHaveLength(restore ? 2 : 1);
  expect(saves[0][1].body.project_fields.pa_ids).toEqual([12]);
  if (restore) expect(saves[1][1].body.project_fields.pa_ids).toEqual([11]);
  expect(await screen.findByDisplayValue(restore ? "合成 PA · E011" : "替代PA · E012")).toBeInTheDocument();
});

it("retains an editable saved draft when save removes its submit capability", async () => {
  const deny = vi.fn();
  const editable = { ...child, quotation: { currency: "CNY" as const, pricing_method: "计件" as const, unit_price: "0.125678" } };
  post.mockResolvedValue(ok({ ...editable, version: 2, can_submit: false, snapshot: { ...editable.snapshot, project_name: "保存后仍可编辑" } }));
  render(<SubprojectApplication application={editable} navigate={vi.fn()} deny={deny} />);
  const name = await screen.findByRole("textbox", { name: "子项目名称" });
  fireEvent.change(name, { target: { value: "保存后仍可编辑" } });
  await waitFor(() => expect(screen.getByRole("button", { name: "发起立项申请" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "发起立项申请" }));
  expect(await screen.findByText("资料已保存，尚未提交；请检查资料和提交权限后重试。")).toBeInTheDocument();
  expect(post.mock.calls.map(([path]) => path)).toEqual(["/api/v1/annotation-projects/subprojects/applications"]);
  expect(name).toHaveValue("保存后仍可编辑");
  expect(name).toBeEnabled();
  expect(screen.getByRole("button", { name: "发起立项申请" })).toBeEnabled();
  expect(deny).not.toHaveBeenCalled();
});

it("offers one action before authoritative submit eligibility for a new application", async () => {
  render(<SubprojectCreate parentId={20} navigate={vi.fn()} />);
  await screen.findByRole("textbox", { name: "子项目名称" });
  await waitFor(() => expect(screen.getByRole("button", { name: "提交立项及报价" })).toBeEnabled());
  expect(screen.queryByRole("button", { name: "保存草稿" })).not.toBeInTheDocument();
});

it.each([{ length: 200, valid: true }, { length: 201, valid: false }])("enforces the 200-character child-name boundary ($length)", async ({ length, valid }) => {
  render(<SubprojectApplication application={{ ...child, quotation: { currency: "CNY", pricing_method: "计件", unit_price: "0.125678" } }} navigate={vi.fn()} deny={vi.fn()} />);
  const name = await screen.findByRole("textbox", { name: "子项目名称" });
  fireEvent.change(name, { target: { value: "项".repeat(length) } });
  await waitFor(() => expect(screen.getByRole("button", { name: "发起立项申请" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "发起立项申请" }));
  if (valid) {
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/subprojects/applications", expect.objectContaining({ body: expect.objectContaining({ project_name: "项".repeat(200) }) })));
  } else {
    expect(await screen.findByText("子项目名称最多 200 字")).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
    expect(name).toHaveValue("项".repeat(201));
  }
});


async function fillNewChild() {
  const name = await screen.findByRole("textbox", { name: "子项目名称" });
  fireEvent.change(name, { target: { value: "一次提交子项目" } });
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "计价方式" }));
  fireEvent.click(await screen.findByText("计件", { selector: ".ant-select-item-option-content" }));
  fireEvent.change(screen.getByRole("textbox", { name: "单价（CNY）" }), { target: { value: "1.25" } });
}

it.each([false, true])("one-click creation saves and completes the correct operation (PMO=%s)", async pmo => {
  const navigate = vi.fn();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.includes("/inheritance") ? { ...preview, default_pm_id: 42 } : { count: 0, items: [] })));
  const saved = { ...child, version: 2, can_direct_initiate: pmo, can_assign_pm: pmo, can_submit: !pmo, initiation_entry: pmo ? "PMO" : "PM" };
  post.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/submit") ? { ...saved, status: "SUBMITTED", can_edit: false } : path.endsWith("/direct-initiate") ? { ...saved, status: "APPROVED", project_id: 77, can_edit: false } : saved)));
  render(<SubprojectApplication parentId={20} pmo={pmo} navigate={navigate} deny={vi.fn()} />);
  const button = await screen.findByRole("button", { name: pmo ? "提交立项及报价" : "发起立项申请" });
  await waitFor(() => expect(button).toBeEnabled());
  expect(screen.queryByRole("button", { name: "保存草稿" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "保存并继续" })).not.toBeInTheDocument();
  await fillNewChild();
  fireEvent.click(button); fireEvent.click(button);
  await waitFor(() => expect(navigate).toHaveBeenCalledWith(pmo ? "/projects/77" : "/applications/9"));
  expect(post).toHaveBeenCalledTimes(2);
  expect(post.mock.calls[0][0]).toBe("/api/v1/annotation-projects/subprojects/applications");
  expect(post.mock.calls[1][0]).toContain(pmo ? "/direct-initiate" : "/submit");
  expect(post.mock.calls[1][1].body.version).toBe(2);
});

async function fillQuote() {
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "计价方式" }));
  fireEvent.click(await screen.findByText("计件", { selector: ".ant-select-item-option-content" }));
  fireEvent.change(screen.getByRole("textbox", { name: "单价（CNY）" }), { target: { value: "1.25" } });
}

it("retries a newly saved application without creating another draft", async () => {
  const navigate = vi.fn();
  const saved = { ...child, version: 7, initiation_entry: "PMO", can_assign_pm: true, entry_source: "PROJECT_DETAIL", entry_parent_id: 20 };
  let submissions = 0;
  post.mockImplementation((path: string) => {
    if (!path.endsWith("/submit")) return Promise.resolve(ok(saved));
    submissions += 1;
    return submissions === 1 ? Promise.reject(new Error("提交响应丢失")) : Promise.resolve(ok({ ...saved, status: "SUBMITTED", can_edit: false }));
  });
  render(<SubprojectCreate parentId={20} navigate={navigate} />);
  const submit = await screen.findByRole("button", { name: "提交立项及报价" });
  await waitFor(() => expect(submit).toBeEnabled(), { timeout: 3000 });
  await fillNewChild();
  fireEvent.click(submit);
  await screen.findByText("提交响应丢失");
  expect(navigate).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "提交立项及报价审核" }));
  await waitFor(() => expect(navigate).toHaveBeenCalledWith("/applications/9"));
  const saves = post.mock.calls.filter(([path]) => path.endsWith("/subprojects/applications"));
  const submissionsMade = post.mock.calls.filter(([path]) => path.endsWith("/submit"));
  expect(saves).toHaveLength(1);
  expect(submissionsMade).toHaveLength(2);
  expect(submissionsMade[0][1]).toEqual(submissionsMade[1][1]);
  expect(submissionsMade[0][1]).toMatchObject({ params: { path: { application_id: 9 } }, body: { version: 7, idempotency_key: expect.any(String) } });
});

it.each([false, true])("reports missing saved operation authority without success navigation (PMO=%s)", async pmo => {
  const navigate = vi.fn();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.includes("/inheritance") ? { ...preview, default_pm_id: 42 } : { count: 0, items: [] })));
  post.mockResolvedValue(ok({ ...child, version: 2, can_submit: false, can_direct_initiate: false, can_assign_pm: pmo, initiation_entry: pmo ? "PMO" : "PM", responsible_pm_id: 42 }));
  render(<SubprojectApplication parentId={20} pmo={pmo} navigate={navigate} deny={vi.fn()} />);
  const button = await screen.findByRole("button", { name: pmo ? "提交立项及报价" : "发起立项申请" });
  await waitFor(() => expect(button).toBeEnabled());
  await fillNewChild();
  fireEvent.click(button);
  expect(await screen.findByText("资料已保存，尚未提交；请检查资料和提交权限后重试。")).toBeInTheDocument();
  expect(post).toHaveBeenCalledTimes(1);
  expect(navigate).not.toHaveBeenCalled();
  expect(screen.getByRole("textbox", { name: "子项目名称" })).toHaveValue("一次提交子项目");
});

it("keeps the selected parent and current page when inheritance finishes loading", async () => {
  const original = get.getMockImplementation()!;
  get.mockImplementation((path: string, request: { params?: { query?: { offset: number }; path?: { parent_id: number } } }) => {
    if (path.includes("parent-options")) {
      const offset = request.params?.query?.offset ?? 0;
      return Promise.resolve(ok({ count: 71, items: [{ id: offset + 1, project_code: `MAIN-${offset + 1}`, project_name: `主项目${offset + 1}`, pm_name: "父项目 PM" }] }));
    }
    if (path.includes("/inheritance")) {
      const id = request.params?.path?.parent_id;
      return Promise.resolve(ok({ ...preview, parent_id: id, snapshot: { ...preview.snapshot, main_project_name: `主项目${id}` } }));
    }
    return original(path, request);
  });
  render(<SubprojectApplication navigate={vi.fn()} deny={vi.fn()} />);
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "主项目" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "下一页选项" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "下一页选项" }));
  fireEvent.click(await screen.findByText("MAIN-21 · 主项目21 · 父项目 PM"));
  await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining("/inheritance"), expect.objectContaining({ params: { path: { parent_id: 21 } } })));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "主项目" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "上一页选项" })).toBeEnabled());
  expect(screen.getByText("共 71 项 · 第 2 页")).toBeInTheDocument();
  expect(screen.getByRole("combobox", { name: "主项目" }).parentElement).toHaveAttribute("title", "MAIN-21 · 主项目21 · 父项目 PM");
});

it("shows frozen L2 and submitted L3 read-only to the PMO reviewer", async () => {
  render(<SubprojectApplication application={{ ...child, can_edit: false, can_submit: false, can_review: true, status: "SUBMITTED", inheritance_snapshot: { snapshot: { security_level: "L2" } }, snapshot: { ...child.snapshot, security_level: "L3" } }} pmo navigate={vi.fn()} deny={vi.fn()} />);
  expect(screen.getByRole("combobox", { name: "密级" })).toBeDisabled();
  expect(screen.getByText("L3")).toBeInTheDocument();
  fireEvent.click(screen.getByText("主项目原始资料（仅供对照）"));
  expect(await screen.findByText("L2")).toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: "固定主项目" })).toHaveValue(child.parent_name);
  expect(get.mock.calls.some(([path]) => path.includes("/inheritance"))).toBe(false);
  expect(post).not.toHaveBeenCalled();
});

it("returns to the parent project detail when opened from /projects/:parentId", async () => {
  sessionStorage.clear();
  const navigate = vi.fn();
  const view = render(
    <PilotNavigationProvider path="/projects/20" userId={7}>
      <div>Parent</div>
    </PilotNavigationProvider>,
  );
  view.rerender(
    <PilotNavigationProvider path="/applications/subprojects/new/parent/20" userId={7}>
      <SubprojectApplication parentId={20} navigate={navigate} deny={vi.fn()} />
    </PilotNavigationProvider>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "返回项目详情" }));
  expect(navigate).toHaveBeenCalledWith("/projects/20");
});
