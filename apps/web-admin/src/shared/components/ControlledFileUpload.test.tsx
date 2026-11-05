import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ControlledFileUpload } from "./ControlledFileUpload";
import { Form } from "antd";
import { ApiError } from "../../features/projects/api";

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock("../api/client", () => ({ erpApi: { POST: post } }));
beforeEach(() => vi.resetAllMocks());

it("can mount an empty upload field controlled by Form", () => {
  render(<AppProviders><Form><Form.Item name="file"><ControlledFileUpload projectId={12} purpose="SIGNING" value={null} onChange={() => {}} /></Form.Item></Form></AppProviders>);
  expect(screen.getByRole("button", { name: "上传文件" })).toBeEnabled();
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});

it("uploads a selected controlled file with project and purpose", async () => {
  post.mockResolvedValue({ data: { file_id: 42, original_name: "profit.xlsx", purpose: "PROFIT", size: 20, content_type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" }, response: new Response() });
  const changed = vi.fn();
  render(<AppProviders><ControlledFileUpload projectId={12} purpose="PROFIT" value={null} onChange={changed} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["sheet"], "profit.xlsx")] } });
  await waitFor(() => expect(changed).toHaveBeenCalledWith(42));
  const options = post.mock.calls[0][1];
  expect(post.mock.calls[0][0]).toBe("/api/v1/integrations/files");
  expect(options.bodySerializer().get("file").name).toBe("profit.xlsx");
  expect(options.bodySerializer().get("project_id")).toBe("12");
  expect(options.bodySerializer().get("purpose")).toBe("PROFIT");
});

it("retains the prior reference after upload failure", async () => {
  post.mockRejectedValue(new Error("上传中断"));
  const changed = vi.fn();
  const denied = vi.fn();
  render(<AppProviders><ControlledFileUpload projectId={12} purpose="PROFIT" value={31} onChange={changed} onDenied={denied} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["sheet"], "profit.xlsx")] } });
  expect(await screen.findByText("上传中断")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /已关联附件 #31/ })).toBeInTheDocument();
  expect(changed).not.toHaveBeenCalled();
  expect(denied).not.toHaveBeenCalled();
});

it.each([401, 403, 404])("propagates upload authorization denial %s without replacing the prior file", async status => {
  post.mockResolvedValue({ error: { detail: "附件权限已撤销" }, response: new Response(null, { status }) });
  const changed = vi.fn();
  const denied = vi.fn();
  render(<AppProviders><ControlledFileUpload projectId={12} purpose="PROFIT" value={31} onChange={changed} onDenied={denied} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["sheet"], "profit.xlsx")] } });
  expect(await screen.findByText("附件权限已撤销")).toBeVisible();
  expect(denied).toHaveBeenCalledWith(expect.any(ApiError));
  expect(denied.mock.calls[0][0].status).toBe(status);
  expect(changed).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: /已关联附件 #31/ })).toBeVisible();
});

it("keeps upload denial local for existing consumers without onDenied", async () => {
  post.mockResolvedValue({ error: { detail: "附件权限已撤销" }, response: new Response(null, { status: 403 }) });
  render(<AppProviders><ControlledFileUpload projectId={12} purpose="SIGNING" value={31} onChange={() => {}} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["sheet"], "profit.xlsx")] } });
  expect(await screen.findByText("附件权限已撤销")).toBeVisible();
  expect(screen.getByRole("button", { name: /已关联附件 #31/ })).toBeVisible();
});

it.each([200, 403])("ignores a late upload response %s after unmount", async status => {
  let resolve!: (value: unknown) => void;
  post.mockImplementation(() => new Promise(r => { resolve = r; }));
  const changed = vi.fn();
  const denied = vi.fn();
  const pending = vi.fn();
  const view = render(<AppProviders><ControlledFileUpload projectId={12} purpose="PROFIT" value={null} onChange={changed} onDenied={denied} onPendingChange={pending} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["sheet"], "profit.xlsx")] } });
  expect(screen.getByRole("status")).toHaveTextContent("正在上传文件");
  view.unmount();
  pending.mockClear();
  await act(async () => resolve(status === 200 ? { data: { file_id: 42, original_name: "profit.xlsx" }, response: new Response() } : { error: { detail: "附件权限已撤销" }, response: new Response(null, { status }) }));
  expect(changed).not.toHaveBeenCalled();
  expect(denied).not.toHaveBeenCalled();
  expect(pending).not.toHaveBeenCalled();
});
