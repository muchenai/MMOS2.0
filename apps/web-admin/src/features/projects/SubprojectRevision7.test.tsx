import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { SubprojectApplication, SubprojectCreate } from "./SubprojectApplication";
import { applicationFixture, legacyCapabilities } from "../../test/fixtures";
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const preview = { flow_revision: 7, parent_id: 20, parent_version: 1, inheritance_token: "new", snapshot: { main_project_name: "主项目", customer_id: 2, customer_name: "客户", task_type: "标注", start_date: "2026-10-01" } };
const child = { ...applicationFixture, flow_revision: 7, id: 19, project_type: "SUBPROJECT" as const, parent_id: 20, parent_version: 1, responsible_pm_id: 1, initiation_entry: "PM" as const, can_assign_pm: false, can_edit: true, can_submit: true, can_direct_initiate: false, inheritance_snapshot: preview, quotation: null, snapshot: { ...preview.snapshot, project_name: "待审批子项目" } };
beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/capabilities") ? { ...legacyCapabilities, flow_revision: 7, operations: { "annotation.create_subproject": true, "annotation.assign_application_pm": false } } : path.includes("/inheritance") ? preview : { count: 0, items: [] })));
  post.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/submit") ? { ...child, status: "SUBMITTED", can_edit: false } : { ...child, version: 2 })));
});
it("allows revision7 PM creation without assignment powers", async () => {
  render(<SubprojectCreate parentId={20} navigate={vi.fn()} />);
  expect(await screen.findByRole("button", { name: "发起立项申请" })).toBeInTheDocument();
  expect(screen.queryByText("当前无权发起子项目立项")).not.toBeInTheDocument();
  expect(screen.queryByRole("textbox", { name: "单价（CNY）" })).not.toBeInTheDocument();
});
it("submits a PM child without quote or PM override", async () => {
  render(<SubprojectApplication application={child} navigate={vi.fn()} deny={vi.fn()} />);
  const action = screen.getByRole("button", { name: "发起立项申请" });
  await waitFor(() => expect(action).toBeEnabled()); fireEvent.click(action);
  await waitFor(() => expect(post.mock.calls.some(([path]) => path.endsWith("/submit"))).toBe(true));
  const save = post.mock.calls.find(([path]) => path.endsWith("/subprojects/applications"));
  expect(save?.[1].body.quotation).toBeNull();
  expect(save?.[1].body.pm_id).toBeUndefined();
});
it("permits PMO direct creation without price and retains invalid partial-price validation", async () => {
  const pmo = { ...child, initiation_entry: "PMO" as const, can_assign_pm: true, can_submit: false, can_direct_initiate: true };
  post.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/direct-initiate") ? { ...pmo, status: "APPROVED", project_id: 8 } : { ...pmo, version: 2 })));
  render(<SubprojectApplication application={pmo} navigate={vi.fn()} deny={vi.fn()} />);
  const action = screen.getByRole("button", { name: "确认立项" });
  await waitFor(() => expect(action).toBeEnabled());
  fireEvent.change(screen.getByRole("textbox", { name: "单价（CNY）" }), { target: { value: "2" } });
  fireEvent.click(action);
  expect(await screen.findByText("请选择计价方式")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox", { name: "单价（CNY）" }), { target: { value: "" } });
  fireEvent.click(action);
  await waitFor(() => expect(post.mock.calls.some(([path]) => path.endsWith("/direct-initiate"))).toBe(true));
  expect(post.mock.calls[0][1].body.quotation).toBeNull();
});
