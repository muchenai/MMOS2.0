import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { SubprojectApplication, SubprojectCreate } from "./SubprojectApplication";
import { applicationFixture, legacyCapabilities, projectFixture } from "../../test/fixtures";
import { ProjectDetail } from "./ProjectDetail";
import { AppProviders } from "../../app/AppProviders";
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const inheritance = { parent_id: 20, parent_version: 3, inheritance_token: "parent", snapshot: { main_project_name: "主项目", customer_id: 2, customer_name: "客户", task_type: "标注", start_date: "2026-10-01" }, quotation: { pricing_method: "计件", unit_price: "999" } };
const child = { ...applicationFixture, id: 9, project_type: "SUBPROJECT" as const, parent_id: 20, parent_version: 3, parent_name: "主项目", initiation_entry: "PMO" as const, initiator_name: "合成PMO", responsible_pm_id: 42, can_assign_pm: true, can_edit: true, can_submit: true, can_direct_initiate: false, can_view_quotation: true, inheritance_snapshot: { snapshot: inheritance.snapshot, inheritance_token: "parent" }, snapshot: { ...inheritance.snapshot, project_name: "子项目" }, quotation: { currency: "CNY" as const, pricing_method: "计件" as const, unit_price: "1.25" }, submission_policy: { kind: "SUBPROJECT_INITIAL" as const, mode: "REQUIRED" as const, direct: false, policy_version_id: 7, blocked_reason: "" } };
beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/capabilities") ? { ...legacyCapabilities, operations: { "annotation.create_subproject": true } } : path.includes("/inheritance") ? inheritance : { items: [], count: 0 })));
  post.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/submit") ? { ...child, status: "SUBMITTED", version: 3, can_edit: false, can_submit: false } : { ...child, version: 2 })));
});
it("denies ordinary PM new-child UI even with its old create permission", async () => {
  render(<SubprojectCreate navigate={vi.fn()} />);
  expect(await screen.findByText("当前无权发起子项目立项")).toBeInTheDocument();
  expect(screen.queryByRole("textbox", { name: "子项目名称" })).not.toBeInTheDocument();
});
it("uses the server review action for a PMO child under REQUIRED", async () => {
  const navigate = vi.fn();
  render(<SubprojectApplication application={child} navigate={navigate} deny={vi.fn()} />);
  const action = await screen.findByRole("button", { name: "提交立项及报价审核" });
  await waitFor(() => expect(action).toBeEnabled()); fireEvent.click(action);
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/submit"), expect.objectContaining({ body: expect.objectContaining({ version: 2 }) })));
  expect(post.mock.calls.some(([path]) => path.endsWith("/direct-initiate"))).toBe(false);
});
it.each([false, true])("accepts authoritative direct approval from submit after policy relaxation (lost response: %s)", async lostResponse => {
  const navigate = vi.fn();
  const approved = { ...child, status: "APPROVED", version: 3, project_id: 73, can_edit: false, can_submit: false };
  let submissions = 0;
  post.mockImplementation((path: string) => {
    if (!path.endsWith("/submit")) return Promise.resolve(ok({ ...child, version: 2 }));
    if (++submissions === 1 && lostResponse) return Promise.reject(new Error("响应丢失"));
    return Promise.resolve(ok(approved));
  });
  render(<SubprojectApplication application={child} navigate={navigate} deny={vi.fn()} />);
  const action = await screen.findByRole("button", { name: "提交立项及报价审核" });
  await waitFor(() => expect(action).toBeEnabled()); fireEvent.click(action);
  if (lostResponse) {
    expect(await screen.findByText("响应丢失")).toBeInTheDocument();
    expect(navigate).not.toHaveBeenCalled();
    await waitFor(() => expect(action).toBeEnabled()); fireEvent.click(action);
  }
  await waitFor(() => expect(navigate).toHaveBeenCalledWith("/projects/73"));
  expect(screen.queryByText("未取得立项操作成功结果，请重试或查看申请状态。")).not.toBeInTheDocument();
  const commands = post.mock.calls.filter(([path]) => path.endsWith("/submit"));
  expect(commands).toHaveLength(lostResponse ? 2 : 1);
  expect(commands[0][1].body.version).toBe(2);
  if (lostResponse) expect(commands[1][1].body).toEqual(commands[0][1].body);
  expect(post.mock.calls.filter(([path]) => !path.endsWith("/submit"))).toHaveLength(1);
});
it.each([
  { direct: false, status: "APPROVED", project_id: null },
  { direct: false, status: "EDITING", project_id: null },
  { direct: true, status: "SUBMITTED", project_id: null },
  { direct: true, status: "APPROVED", project_id: null },
])("rejects incomplete or impossible success response $direct / $status", async ({ direct, status, project_id }) => {
  const navigate = vi.fn();
  post.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/submit") || path.endsWith("/direct-initiate") ? { ...child, status, project_id } : { ...child, version: 2, can_direct_initiate: direct })));
  render(<SubprojectApplication application={child} navigate={navigate} deny={vi.fn()} />);
  const action = await screen.findByRole("button", { name: "提交立项及报价审核" });
  await waitFor(() => expect(action).toBeEnabled()); fireEvent.click(action);
  expect(await screen.findByText("未取得立项操作成功结果，请重试或查看申请状态。")).toBeInTheDocument();
  expect(navigate).not.toHaveBeenCalled();
});
it("shows the current policy blocked reason once", async () => {
  render(<SubprojectApplication application={{ ...child, submission_policy: { ...child.submission_policy, blocked_reason: "没有有效审核人" } }} navigate={vi.fn()} deny={vi.fn()} />);
  expect(await screen.findAllByText("没有有效审核人")).toHaveLength(1);
});
it.each(["没有有效审核人", "当前规则已变更，请刷新"])("retains a distinct current warning beside the frozen rule: %s", async reason => {
  render(<SubprojectApplication application={{ ...child, quotation_policy: { ...child.submission_policy, blocked_reason: "没有有效审核人" }, submission_policy: { ...child.submission_policy, blocked_reason: reason } }} navigate={vi.fn()} deny={vi.fn()} />);
  expect(await screen.findAllByText("没有有效审核人")).toHaveLength(1);
  expect(screen.getAllByText(reason)).toHaveLength(1);
});
it("renders redacted existing-child quotation as no access and preserves permitted withdrawal", async () => {
  render(<SubprojectApplication application={{ ...child, can_edit: false, can_assign_pm: false, can_submit: false, can_withdraw: true, can_view_quotation: false, quotation: null }} navigate={vi.fn()} deny={vi.fn()} />);
  expect(await screen.findByText("当前无权查看此申请的报价")).toBeInTheDocument();
  expect(screen.queryByRole("textbox", { name: "单价（CNY）" })).not.toBeInTheDocument();
  expect(screen.queryByDisplayValue("999")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "撤回申请" })).toBeEnabled();
  expect(get.mock.calls.some(([path]) => path.includes("/inheritance"))).toBe(false);
});
it("keeps the project amendment entry when the server permits only a review request", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("quotation-amendment-context") ? { capabilities: { can_apply: false, can_request: true } } : { ...projectFixture, status: "OPERATING", quotation_summary: { quote_id: 21, quote_round: 1, latest_quote_status: "SUCCEEDED", has_newer_quote: false } })));
  render(<AppProviders><ProjectDetail id={1} manageAll={false} navigate={vi.fn()} capabilities={{ ...legacyCapabilities, permissions_mode: "GRANULAR", operations: { "annotation.view_project": true, "annotation.view_quotation": true, "annotation.request_quotation_amendment": true } }} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "更多操作" }));
  expect(await screen.findByRole("menuitem", { name: "修改报价" })).toBeInTheDocument();
});
