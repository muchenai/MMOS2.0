import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import type { ReactNode } from "react";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { clearAllPersistedPageStates } from "../../shared/navigation/pageStateStore";
import { ExternalPeoplePage, ExternalPersonDetail } from "./ExternalPeople";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response(null, { status: 200 }) });
const person = { id: 3, subject_code: "EXT0003", display_name: "外部张三", identity_status: "UNVERIFIED", version: 4, projects: [{ project_id: 1, project_code: "P001", project_name: "项目一" }], first_work_date: "2026-10-01", last_work_date: "2026-10-12", can_manage: false };
const detail = { ...person, sources: [{ id: 8, project_id: 1, project_code: "P001", project_name: "项目一", logical_source_id: "source-a", source_name: "十月产出", version: 2 }], fact_count: 1, facts: [{ id: 9, project_id: 1, project_code: "P001", project_name: "项目一", work_date: "2026-10-01", work_type: "标注", source_record_key: "row-9" }] };
const managedDetail = { ...detail, can_manage: true, can_verify: true, can_merge: true, can_split: true };
const mount = (component: ReactNode) => render(<ConfigProvider theme={{ token: { motion: false } }}>{component}</ConfigProvider>);
beforeEach(() => {
  clearAllPersistedPageStates();
  window.history.replaceState(null, "", "/external-people");
  get.mockReset(); post.mockReset();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/facts") ? { count: 1, items: detail.facts } : path.endsWith("/{subject_id}") ? detail : { count: 1, items: [person] })));
});

it("loads a scoped registry and sends search and paging to the server", async () => {
  get.mockResolvedValue(ok({ count: 21, items: [person] }));
  mount(<ExternalPeoplePage navigate={vi.fn()} />);
  expect(await screen.findByText("EXT0003")).toBeVisible();
  expect(screen.getByText("外部张三")).toBeVisible();
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索外部人员" }), { target: { value: "张三" } });
  fireEvent.keyDown(screen.getByRole("searchbox", { name: "搜索外部人员" }), { key: "Enter", code: "Enter" });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/annotation-projects/external-people", expect.objectContaining({ params: { query: { search: "张三", current_only: true, offset: 0, limit: 20 } } })));
  fireEvent.click(await screen.findByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/annotation-projects/external-people", expect.objectContaining({ params: { query: { search: "张三", current_only: true, offset: 20, limit: 20 } } })));
});

it("only links a confirmed current project and shows history without a shortcut", async () => {
  const navigate = vi.fn();
  get.mockImplementation(async (_path: string, options: { params: { query: { current_only: boolean } } }) => ok({
    count: 2, items: [person, { ...person, id: 4, subject_code: "EXT0004", projects: options.params.query.current_only ? [] : person.projects }],
  }));
  mount(<ExternalPeoplePage navigate={navigate} />);
  const shortcut = await screen.findByRole("button", { name: "P001 项目一 · 产量" });
  expect(screen.getByText("暂无明确的当前项目")).toBeVisible();
  fireEvent.click(shortcut);
  expect(navigate).toHaveBeenCalledWith("/projects/1/external-metrics");
  fireEvent.click(screen.getByText("参与历史", { exact: true }));
  expect(await screen.findByText("参与历史 · 共 2 人")).toBeVisible();
  expect(screen.queryByRole("button", { name: /产量/ })).not.toBeInTheDocument();
});

it("shows source and fact history without management controls for a scoped reader", async () => {
  mount(<ExternalPersonDetail id={3} navigate={vi.fn()} />);
  expect(await screen.findByText("十月产出")).toBeVisible();
  expect(await screen.findByText("row-9")).toBeVisible();
  expect(screen.queryByRole("button", { name: "核实身份" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "关联档案" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "拆分同名人员" })).not.toBeInTheDocument();
});

it("submits the displayed version and reason and retains the draft on conflict", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/facts") ? { count: 1, items: detail.facts } : managedDetail)));
  post.mockResolvedValue({ error: { detail: "资料已更新，请重新加载" }, response: new Response(null, { status: 409 }) });
  mount(<ExternalPersonDetail id={3} navigate={vi.fn()} manageEnabled />);
  fireEvent.click(await screen.findByRole("button", { name: "核实身份" }));
  const modal = within(screen.getByRole("dialog"));
  fireEvent.change(modal.getByRole("textbox", { name: "操作原因" }), { target: { value: "已核对原始产出记录" } });
  fireEvent.click(modal.getByRole("button", { name: "确认核实" }));
  await waitFor(() => expect(modal.getByText("资料已更新，请重新加载")).toBeVisible());
  expect(modal.getByRole("textbox", { name: "操作原因" })).toHaveValue("已核对原始产出记录");
  expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/external-people/{subject_id}/verify", { params: { path: { subject_id: 3 } }, body: { version: 4, reason: "已核对原始产出记录" } });
});

it("requires the independent management capability even when the detail can be managed", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/facts") ? { count: 1, items: detail.facts } : managedDetail)));
  mount(<ExternalPersonDetail id={3} navigate={vi.fn()} />);
  expect(await screen.findByText("十月产出")).toBeVisible();
  expect(screen.queryByRole("button", { name: "核实身份" })).not.toBeInTheDocument();
});

it("links only the explicitly selected target using both displayed versions", async () => {
  const target = { ...person, id: 5, subject_code: "EXT0005", display_name: "已核对目标", version: 7, can_manage: true };
  const navigate = vi.fn();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/facts") ? { count: 1, items: detail.facts } : path.endsWith("/external-people") ? { count: 1, items: [target] } : managedDetail)));
  post.mockResolvedValue(ok({ ...detail, ...target }));
  mount(<ExternalPersonDetail id={3} navigate={navigate} manageEnabled />);
  fireEvent.click(await screen.findByRole("button", { name: "关联档案" }));
  const modal = within(screen.getByRole("dialog"));
  fireEvent.change(modal.getByRole("textbox", { name: "操作原因" }), { target: { value: "已逐一核对两个来源" } });
  expect(modal.getByRole("button", { name: "确认关联" })).toBeDisabled();
  fireEvent.click(await modal.findByRole("radio"));
  fireEvent.click(modal.getByRole("button", { name: "确认关联" }));
  await waitFor(() => expect(navigate).toHaveBeenCalledWith("/external-people/5"));
  expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/external-people/{subject_id}/link", { params: { path: { subject_id: 3 } }, body: { version: 4, target_subject_id: 5, target_version: 7, reason: "已逐一核对两个来源" } });
});

it("splits only selected facts and requires a new display name and reason", async () => {
  const facts = [...detail.facts, { ...detail.facts[0], id: 10, source_record_key: "row-10" }];
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/facts") ? { count: 2, items: facts } : managedDetail)));
  post.mockResolvedValue(ok({ ...detail, id: 6 }));
  const navigate = vi.fn();
  mount(<ExternalPersonDetail id={3} navigate={navigate} manageEnabled />);
  const history = within(await screen.findByRole("region", { name: "产出参与历史" }));
  fireEvent.click((await history.findAllByRole("checkbox"))[1]);
  fireEvent.click(screen.getByRole("button", { name: "拆分同名人员" }));
  const modal = within(screen.getByRole("dialog"));
  expect(modal.getByRole("button", { name: "确认拆分" })).toBeDisabled();
  fireEvent.change(modal.getByRole("textbox", { name: "拆分后姓名" }), { target: { value: "张三乙" } });
  fireEvent.change(modal.getByRole("textbox", { name: "操作原因" }), { target: { value: "选中记录属于另一位同名人员" } });
  fireEvent.click(modal.getByRole("button", { name: "确认拆分" }));
  await waitFor(() => expect(navigate).toHaveBeenCalledWith("/external-people/6"));
  expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/external-people/{subject_id}/split", { params: { path: { subject_id: 3 } }, body: { version: 4, fact_ids: [9], reason: "选中记录属于另一位同名人员", display_name: "张三乙" } });
});

it("clears the profile and open command when authorization is denied", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/facts") ? { count: 1, items: detail.facts } : managedDetail)));
  post.mockResolvedValue({ error: { detail: "权限已撤回" }, response: new Response(null, { status: 403 }) });
  mount(<ExternalPersonDetail id={3} navigate={vi.fn()} manageEnabled />);
  fireEvent.click(await screen.findByRole("button", { name: "核实身份" }));
  const modal = within(screen.getByRole("dialog"));
  fireEvent.change(modal.getByRole("textbox", { name: "操作原因" }), { target: { value: "核对理由" } });
  fireEvent.click(modal.getByRole("button", { name: "确认核实" }));
  expect(await screen.findByText("当前无权访问或记录不存在，已清除页面资料。")).toBeVisible();
  expect(screen.queryByText("十月产出")).not.toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("locks pending commands and ignores a late success after the dialog closes", async () => {
  let complete!: (value: ReturnType<typeof ok>) => void;
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/facts") ? { count: 1, items: detail.facts } : managedDetail)));
  post.mockImplementation(() => new Promise(resolve => { complete = resolve; }));
  const navigate = vi.fn();
  mount(<ExternalPersonDetail id={3} navigate={navigate} manageEnabled />);
  fireEvent.click(await screen.findByRole("button", { name: "核实身份" }));
  const modal = within(screen.getByRole("dialog"));
  fireEvent.change(modal.getByRole("textbox", { name: "操作原因" }), { target: { value: "核对理由" } });
  const confirm = modal.getByRole("button", { name: "确认核实" });
  fireEvent.click(confirm);
  fireEvent.click(confirm);
  expect(post).toHaveBeenCalledTimes(1);
  fireEvent.click(modal.getByRole("button", { name: /取\s*消/ }));
  const reads = get.mock.calls.length;
  await act(async () => complete(ok({ ...detail, id: 99 })));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(navigate).not.toHaveBeenCalled();
  expect(get).toHaveBeenCalledTimes(reads);
});

it("preserves only explicitly selected facts across server pages", async () => {
  get.mockImplementation((path: string, request: { params?: { query?: { offset?: number } } }) => Promise.resolve(ok(path.endsWith("/facts")
    ? { count: 21, items: request.params?.query?.offset ? [{ ...detail.facts[0], id: 29, source_record_key: "row-29" }] : detail.facts }
    : managedDetail)));
  post.mockResolvedValue(ok({ ...detail, id: 6 }));
  mount(<ExternalPersonDetail id={3} navigate={vi.fn()} manageEnabled />);
  const history = within(await screen.findByRole("region", { name: "产出参与历史" }));
  fireEvent.click((await history.findAllByRole("checkbox"))[1]);
  fireEvent.click(history.getByTitle("2"));
  expect(await history.findByText("row-29")).toBeVisible();
  fireEvent.click((await history.findAllByRole("checkbox"))[1]);
  fireEvent.click(screen.getByRole("button", { name: "拆分同名人员" }));
  const modal = within(screen.getByRole("dialog"));
  fireEvent.change(modal.getByRole("textbox", { name: "拆分后姓名" }), { target: { value: "张三乙" } });
  fireEvent.change(modal.getByRole("textbox", { name: "操作原因" }), { target: { value: "跨页选定的两条记录已核对" } });
  fireEvent.click(modal.getByRole("button", { name: "确认拆分" }));
  await waitFor(() => expect(post).toHaveBeenCalled());
  expect(post.mock.calls[0][1].body.fact_ids).toEqual([9, 29]);
});


it("filters the registry by a project selected from the authorized project list", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/projects")
    ? { count: 1, items: [{ project_id: 42, project_name: "可见项目" }] }
    : { count: 1, items: [person] }));
  mount(<ExternalPeoplePage navigate={vi.fn()} />);
  await screen.findByText("EXT0003");
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "筛选项目" }));
  fireEvent.click(await screen.findByText("可见项目"));
  await waitFor(() => expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/external-people",
    expect.objectContaining({ params: { query: { search: "", current_only: true, offset: 0, limit: 20, project_id: 42 } } }),
  ));
});


it("keeps the last successful list on a transient refresh failure", async () => {
  mount(<ExternalPeoplePage navigate={vi.fn()} />);
  expect(await screen.findByText("EXT0003")).toBeVisible();
  get.mockResolvedValueOnce({ error: { detail: "暂时不可用" }, response: new Response(null, { status: 503 }) });
  fireEvent.click(screen.getByRole("button", { name: "刷新名单" }));
  expect(await screen.findByText("名单刷新失败，显示上次结果")).toBeVisible();
  expect(screen.getByText("EXT0003")).toBeVisible();
});

it("resolves a visible project conflict with the displayed version and preserves the reason on conflict", async () => {
  const conflicting = { ...managedDetail, relation_review_state: 'PENDING_REVIEW', can_resolve_project_conflict: true };
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/facts') ? { count: 1, items: detail.facts } : conflicting)));
  post.mockResolvedValue({ error: { detail: '记录已更新，请刷新后核对' }, response: new Response(null, { status: 409 }) });
  mount(<ExternalPersonDetail id={3} navigate={vi.fn()} manageEnabled />);
  fireEvent.click(await screen.findByRole('button', { name: '核对当前项目' }));
  const dialog = within(screen.getByRole('dialog'));
  expect(dialog.getByRole('button', { name: '确认当前项目' })).toBeDisabled();
  fireEvent.mouseDown(dialog.getByRole('combobox', { name: '确认保留的当前项目' }));
  fireEvent.click(await screen.findByText('P001 项目一', { selector: '.ant-select-item-option-content' }));
  fireEvent.change(dialog.getByRole('textbox', { name: '操作原因' }), { target: { value: '已核对当前实际工作项目' } });
  fireEvent.click(dialog.getByRole('button', { name: '确认当前项目' }));
  await screen.findByText('记录已更新，请刷新后核对');
  expect(post).toHaveBeenCalledWith('/api/v1/annotation-projects/external-people/{subject_id}/project-conflict', {
    params: { path: { subject_id: 3 } }, body: { version: 4, project_id: 1, reason: '已核对当前实际工作项目' },
  });
  expect(dialog.getByRole('textbox', { name: '操作原因' })).toHaveValue('已核对当前实际工作项目');
});

it("persists filters and cached project label across unmount, respects explicit URL project_id, isolates accounts, and resets cleanly", async () => {
  get.mockImplementation(async (path: string) => ok(
    path.endsWith("/projects")
      ? { count: 1, items: [{ project_id: 42, project_name: "可见项目" }] }
      : { count: 25, items: [person] },
  ));
  const renderPage = (userId: number, showList: boolean) => (
    <ConfigProvider theme={{ token: { motion: false } }}>
      <PilotNavigationProvider key={userId} path={showList ? "/external-people" : "/external-people/3"} userId={userId}>
        {showList ? <ExternalPeoplePage navigate={vi.fn()} /> : <div data-testid="detail" />}
      </PilotNavigationProvider>
    </ConfigProvider>
  );
  const view = render(renderPage(1, true));
  await screen.findByText("EXT0003");
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索外部人员" }), { target: { value: "张三" } });
  fireEvent.keyDown(screen.getByRole("searchbox", { name: "搜索外部人员" }), { key: "Enter" });
  fireEvent.click(screen.getByText("参与历史", { exact: true }));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "筛选项目" }));
  fireEvent.click(await screen.findByText("可见项目"));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/external-people",
    expect.objectContaining({ params: { query: { search: "张三", current_only: false, offset: 0, limit: 20, project_id: 42 } } }),
  ));

  // Unmount to detail and remount -> cached label "可见项目" renders without flashing "项目 #42"
  view.rerender(renderPage(1, false));
  expect(screen.getByTestId("detail")).toBeInTheDocument();
  view.rerender(renderPage(1, true));
  await waitFor(() => expect(screen.getByRole("searchbox", { name: "搜索外部人员" })).toHaveValue("张三"));
  expect(screen.getByText("可见项目")).toBeInTheDocument();
  expect(screen.queryByText("项目 #42")).not.toBeInTheDocument();
  expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/external-people",
    expect.objectContaining({ params: { query: { search: "张三", current_only: false, offset: 0, limit: 20, project_id: 42 } } }),
  );

  // Account switch isolates persisted filters
  view.rerender(renderPage(2, true));
  await waitFor(() => expect(screen.getByRole("searchbox", { name: "搜索外部人员" })).toHaveValue(""));
  expect(screen.queryByText("可见项目")).not.toBeInTheDocument();

  // Explicit URL ?project_id=99 overrides persisted state, and 重置筛选 resets current_only=true and clears URL param
  view.unmount();
  window.history.replaceState(null, "", "/external-people?project_id=99");
  render(renderPage(1, true));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/external-people",
    expect.objectContaining({ params: { query: expect.objectContaining({ project_id: 99, offset: 0 }) } }),
  ));
  fireEvent.click(screen.getByRole("button", { name: "重置筛选" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/external-people",
    expect.objectContaining({ params: { query: { search: "", current_only: true, offset: 0, limit: 20 } } }),
  ));
  expect(window.location.search).toBe("");
});
