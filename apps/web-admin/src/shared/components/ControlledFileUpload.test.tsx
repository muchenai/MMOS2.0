import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ControlledFileUpload } from "./ControlledFileUpload";
import { Form } from "antd";

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock("../api/client", () => ({ erpApi: { POST: post } }));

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
  render(<AppProviders><ControlledFileUpload projectId={12} purpose="PROFIT" value={31} onChange={changed} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["sheet"], "profit.xlsx")] } });
  expect(await screen.findByText("上传中断")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /已关联附件 #31/ })).toBeInTheDocument();
  expect(changed).not.toHaveBeenCalled();
});
