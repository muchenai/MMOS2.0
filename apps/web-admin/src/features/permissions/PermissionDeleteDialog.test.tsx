import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import type { Schema } from "../projects/api";
import { PermissionDeleteDialog } from "./PermissionDeleteDialog";
import type { State } from "./api";

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const preview: Schema["AuthorizationPreview"] = { preview_token: "delete-token", affected_count: 1, revision: 9, notice: "预览有效期 300 秒", changes: [{ person_id: 4, name: "员工甲", before: [{ permission_code: "annotation.view_project", effective_scope: "none", allows: [], denies: [{ source: "人员明确禁止", scope: "self", department_ids: [], person_ids: [], valid_until: null }] }], after: [{ permission_code: "annotation.view_project", effective_scope: "self", allows: [{ source: "项目角色", scope: "self", department_ids: [], person_ids: [], valid_until: null }], denies: [] }] }] };
const record: Schema["AuthorizationRecord"] = { kind: "exception", id: 12, name: "", description: "", person_id: 4, effect: "deny", is_active: true, is_legacy_source: false, reason: "原始禁止原因", target_type: "person", include_descendants: false, valid_from: null, valid_until: "2026-12-31T00:00:00Z", scopes: [{ permission_code: "annotation.view_project", scope: "self", department_ids: [], person_ids: [] }] };
const data: State = { revision: 9, notice: "", catalog: [], roles: [], bindings: [], exceptions: [record], departments: [], positions: [], people: [{ id: 4, name: "员工甲", employee_no: "E4", status: "ACTIVE", department_id: null, parent_id: null }], legacy: [], events: [] };
beforeEach(() => { vi.clearAllMocks(); post.mockResolvedValue(ok(preview)); });
function open() {
  const onSaved = vi.fn(), onClose = vi.fn(), onDenied = vi.fn();
  const view = render(<AppProviders><PermissionDeleteDialog initial={record} data={data} onClose={onClose} onSaved={onSaved} onDenied={onDenied} /></AppProviders>);
  return { ...view, onSaved, onClose, onDenied };
}
async function previewReason() {
  fireEvent.change(screen.getByLabelText("删除原因"), { target: { value: "清理禁止规则" } });
  fireEvent.click(screen.getByRole("button", { name: "预览删除影响" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "确认撤销并归档" })).toBeEnabled());
}
it("warns that deny removal may expand access and shows the exact original record", () => {
  open();
  expect(screen.getByText(/删除明确禁止规则可能扩大/)).toBeInTheDocument();
  expect(screen.getByText("#12")).toBeInTheDocument();
  expect(screen.getByText("员工甲 (#4)")).toBeInTheDocument();
  expect(screen.getByText("原始禁止原因")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "确认撤销并归档" })).toBeDisabled();
});
it("rejects whitespace reasons before requesting a preview", () => {
  open();
  fireEvent.change(screen.getByLabelText("删除原因"), { target: { value: "   " } });
  fireEvent.click(screen.getByRole("button", { name: "预览删除影响" }));
  expect(screen.getByText("请填写删除原因（最多 1000 字）。")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
it("invalidates a preview immediately when its reason changes", async () => {
  open(); await previewReason();
  fireEvent.change(screen.getByLabelText("删除原因"), { target: { value: "原因已更改" } });
  expect(screen.getByRole("button", { name: "确认撤销并归档" })).toBeDisabled();
});
it("discards a prior token when a replacement preview fails", async () => {
  open(); await previewReason();
  post.mockResolvedValueOnce({ error: { detail: "预览失败" }, response: new Response(null, { status: 500 }) });
  fireEvent.click(screen.getByRole("button", { name: /预览删除影响/ }));
  expect(await screen.findByText("预览失败")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "确认撤销并归档" })).toBeDisabled();
});
it("ignores a late preview response after the reason changes", async () => {
  let resolve!: (value: ReturnType<typeof ok>) => void;
  post.mockReturnValue(new Promise(done => { resolve = done; }));
  open();
  fireEvent.change(screen.getByLabelText("删除原因"), { target: { value: "首次原因" } });
  fireEvent.click(screen.getByRole("button", { name: "预览删除影响" }));
  fireEvent.change(screen.getByLabelText("删除原因"), { target: { value: "新原因" } });
  await act(async () => resolve(ok(preview)));
  expect(screen.getByRole("button", { name: "确认撤销并归档" })).toBeDisabled();
  expect(screen.queryByText(/影响预览/)).not.toBeInTheDocument();
});
it("ignores a late response after cancel even before the parent unmounts", async () => {
  let resolve!: (value: ReturnType<typeof ok>) => void;
  post.mockReturnValue(new Promise(done => { resolve = done; }));
  const { onClose } = open();
  fireEvent.change(screen.getByLabelText("删除原因"), { target: { value: "首次原因" } });
  fireEvent.click(screen.getByRole("button", { name: "预览删除影响" }));
  fireEvent.click(screen.getByRole("button", { name: /^取\s*消$/ }));
  await act(async () => resolve(ok(preview)));
  expect(onClose).toHaveBeenCalledOnce();
  expect(screen.getByRole("button", { name: "确认撤销并归档" })).toBeDisabled();
});
it.each([409, 500])("requires another preview after a %s deletion failure", async status => {
  const { onSaved } = open(); await previewReason();
  post.mockResolvedValueOnce({ error: { detail: "删除失败，请重新预览" }, response: new Response(null, { status }) });
  fireEvent.click(screen.getByRole("button", { name: "确认撤销并归档" }));
  expect(await screen.findByText(/删除失败，请重新预览/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "确认撤销并归档" })).toBeDisabled();
  expect(onSaved).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: /预览删除影响/ }));
  await waitFor(() => expect(screen.getByRole("button", { name: "确认撤销并归档" })).toBeEnabled());
});
it("closes on a forbidden preview and forwards the denial", async () => {
  post.mockResolvedValue({ error: { detail: "权限撤回" }, response: new Response(null, { status: 403 }) });
  const { onClose, onDenied } = open();
  fireEvent.change(screen.getByLabelText("删除原因"), { target: { value: "删除原因" } });
  fireEvent.click(screen.getByRole("button", { name: "预览删除影响" }));
  await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
  expect(onDenied.mock.calls[0][0].status).toBe(403);
});
it("sends only kind, ID, reason and token and prevents duplicate confirmation", async () => {
  const { onSaved } = open(); await previewReason();
  let resolve!: (value: ReturnType<typeof ok>) => void;
  post.mockReturnValueOnce(new Promise(done => { resolve = done; }));
  const confirm = screen.getByRole("button", { name: "确认撤销并归档" });
  fireEvent.click(confirm); fireEvent.click(confirm);
  expect(screen.getByRole("button", { name: /^取\s*消$/ })).toBeDisabled();
  expect(screen.getByLabelText("删除原因")).toBeDisabled();
  expect(post.mock.calls).toEqual([
    ["/api/v1/iam/authorization/delete-preview", { body: { kind: "exception", id: 12, reason: "清理禁止规则" } }],
    ["/api/v1/iam/authorization/delete", { body: { kind: "exception", id: 12, reason: "清理禁止规则", preview_token: "delete-token" } }],
  ]);
  await act(async () => resolve(ok({ id: 12, kind: "exception", revision: 10 })));
  expect(onSaved).toHaveBeenCalledOnce();
});
