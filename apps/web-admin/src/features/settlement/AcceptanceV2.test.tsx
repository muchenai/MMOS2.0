import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { AcceptanceV2Actions, AcceptanceV2Editor } from "./AcceptanceV2";
import { AcceptanceTable } from "./AcceptancePage";
import type { Acceptance } from "./api";

const { post, patch } = vi.hoisted(() => ({ post: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { POST: post, PATCH: patch } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const batch = { acceptance_id: 5, project_id: 12, workflow_version: 2, version: 3, title: "十月验收", delivery_scope: "一期数据", amount: "0.00", status: "DRAFT", sequence: 1, submission_number: 0, period_start: "2026-10-01", period_end: "2026-10-07", quantity_description: "一千条", evidence_file_id: 30, acceptance_file_id: null, acceptance_url: "", remarks: "", material_url: "", is_final: false, can_submit: true, can_edit: true, can_review: false, can_withdraw: false, can_retry_billing: false } as Acceptance;
beforeEach(() => { vi.clearAllMocks(); post.mockResolvedValue(ok(batch)); patch.mockResolvedValue(ok(batch)); });

it("reviews from the acceptance page with version and a required return reason", async () => {
  render(<AppProviders><AcceptanceV2Actions batch={{ ...batch, status: "SUBMITTED", can_edit: false, can_submit: false, can_review: true }} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "审核验收" }));
  fireEvent.click(screen.getByRole("button", { name: "退回验收" }));
  await screen.findByText("请填写退回原因");
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("审核意见"), { target: { value: "补充材料" } });
  fireEvent.click(screen.getByRole("button", { name: "退回验收" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/review"), expect.objectContaining({ body: { version: 3, approve: false, reason: "补充材料" } })));
});

it("requires a screenshot and period for V2 submission, while allowing zero amount", async () => {
  render(<AppProviders><AcceptanceV2Editor projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "新增验收批次" }));
  fireEvent.change(screen.getByLabelText("批次名称"), { target: { value: "十月验收" } });
  fireEvent.change(screen.getByLabelText("交付范围"), { target: { value: "一期数据" } });
  fireEvent.change(screen.getByLabelText("验收金额（CNY）"), { target: { value: "0" } });
  fireEvent.click(screen.getByRole("button", { name: "保存并提交" }));
  expect(await screen.findByText("请填写开始日期")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("开始日期"), { target: { value: "2026-10-01" } });
  fireEvent.change(screen.getByLabelText("结束日期"), { target: { value: "2026-10-07" } });
  fireEvent.change(screen.getByLabelText("数据量描述"), { target: { value: "一千条" } });
  fireEvent.click(screen.getByRole("button", { name: "保存并提交" }));
  expect(await screen.findByText("请上传验收截图")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("creates a new batch after closing and reopening the new batch editor", async () => {
  render(<AppProviders><AcceptanceV2Editor projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "新增验收批次" }));
  fireEvent.change(screen.getByLabelText("批次名称"), { target: { value: "首批" } });
  fireEvent.change(screen.getByLabelText("交付范围"), { target: { value: "范围一" } });
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  fireEvent.click(screen.getByRole("button", { name: "新增验收批次" }));
  fireEvent.change(screen.getByLabelText("批次名称"), { target: { value: "次批" } });
  fireEvent.change(screen.getByLabelText("交付范围"), { target: { value: "范围二" } });
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(patch).not.toHaveBeenCalled();
});

it("submits an existing V2 draft with version and does not require positive amount", async () => {
  const changed = vi.fn();
  render(<AppProviders><AcceptanceV2Actions batch={batch} onChanged={changed} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "提交验收" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/acceptances/{acceptance_id}/submit", expect.objectContaining({ body: { version: 3 } })));
  expect(changed).toHaveBeenCalledOnce();
});

it("shows withdraw and retry only when V2 capabilities allow them", () => {
  render(<AppProviders><AcceptanceV2Actions batch={{ ...batch, status: "SUBMITTED", can_edit: false, can_submit: false, can_withdraw: true, can_retry_billing: true }} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(screen.getByRole("button", { name: "撤回验收" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "重试财务交接" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "登记客户确认" })).not.toBeInTheDocument();
});

it("renders V2 billing and invoice status in readable terms", () => {
  render(<AppProviders><AcceptanceTable items={[{ ...batch, status: "PROCESSING", can_edit: false, can_submit: false, invoice_status: "UNINVOICED", billing_request_status: "PENDING", billing_error_code: "", project_status: "PAUSED" }]} navigate={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(screen.getByText("待开票")).toBeInTheDocument();
  expect(screen.getByText("已暂停")).toBeInTheDocument();
});

it("keeps save blocked until both concurrent uploads finish", async () => {
  let finishEvidence!: (value: unknown) => void;
  let finishDocument!: (value: unknown) => void;
  post.mockImplementation((path: string, options: { body: { purpose: string } }) => {
    if (path !== "/api/v1/integrations/files") return Promise.resolve(ok(batch));
    return new Promise((resolve) => { if (options.body.purpose === "EVIDENCE") finishEvidence = resolve; else finishDocument = resolve; });
  });
  render(<AppProviders><AcceptanceV2Editor batch={batch} projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "编辑批次" }));
  const inputs = screen.getAllByLabelText("上传受控文件");
  fireEvent.change(inputs[0], { target: { files: [new File(["image"], "proof.png")] } });
  fireEvent.change(inputs[1], { target: { files: [new File(["document"], "acceptance.pdf")] } });
  expect(screen.getByRole("button", { name: "保存草稿" })).toBeDisabled();
  await act(async () => finishEvidence(ok({ file_id: 44, original_name: "proof.png", purpose: "EVIDENCE", size: 5, content_type: "image/png" })));
  expect(screen.getByRole("button", { name: "保存草稿" })).toBeDisabled();
  await act(async () => finishDocument(ok({ file_id: 45, original_name: "acceptance.pdf", purpose: "ACCEPTANCE", size: 8, content_type: "application/pdf" })));
  await waitFor(() => expect(screen.getByRole("button", { name: "保存草稿" })).toBeEnabled());
});
