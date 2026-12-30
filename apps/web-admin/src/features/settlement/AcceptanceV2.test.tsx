import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { ConfigProvider } from "antd";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { fillDateInput } from "../../test/dateInput";
import { TODO_CHANGED } from "../todos/api";
import { AcceptanceV2Actions, AcceptanceV2Editor } from "./AcceptanceV2";
import { AcceptanceTaxCorrection } from "./AcceptanceTax";
import { AcceptanceReview, AcceptanceReviewContext } from "./AcceptanceReview";
import { settlementApi } from "./api";
import { AcceptanceTable } from "./AcceptancePage";
import type { Acceptance } from "./api";

const { post, patch } = vi.hoisted(() => ({ post: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { POST: post, PATCH: patch } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const batch = { acceptance_id: 5, project_id: 12, project_name: "验收项目", project_code: "P12", workflow_version: 2, version: 3, title: "十月验收", tax_basis: "EXCLUSIVE", delivery_scope: "一期数据", amount: "0.00", status: "DRAFT", sequence: 1, submission_number: 0, period_start: "2026-10-01", period_end: "2026-10-07", quantity_description: "1000", evidence_file_id: 30, acceptance_file_id: null, acceptance_url: "", remarks: "", material_url: "", is_final: false, can_submit: true, can_edit: true, can_review: false, can_withdraw: false, can_retry_billing: false } as Acceptance;
beforeEach(() => { vi.clearAllMocks(); post.mockResolvedValue(ok(batch)); patch.mockResolvedValue(ok(batch)); });

it("补录含税历史批次时默认含税并按口径自动测算税额", async () => {
  render(<AppProviders><AcceptanceTaxCorrection batch={{ ...batch, amount: "106000.00", tax_basis: null, can_correct_tax: true }} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "补录验收税额" }));
  expect(await screen.findByLabelText("本批实际税额")).toHaveValue("6000.00");
  expect(screen.getByText(/计算口径：验收金额 ÷ 1\.06 × 0\.06/)).toBeInTheDocument();
  expect(screen.getByText(/当前口径测算：6000\.00 元/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("补录或更正原因"), { target: { value: "按原单补录" } });
  fireEvent.click(screen.getByRole("button", { name: /确\s*定/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/tax-corrections"), expect.objectContaining({ body: { version: 3, tax_basis: "INCLUSIVE", tax_amount: "6000.00", reason: "按原单补录", idempotency_key: expect.any(String) } })));
});

it("explains immediate project closure for revision7 final approval", async () => {
  render(<AppProviders><AcceptanceReview submitReview={body => settlementApi.review(5, body)} batch={{ ...batch, flow_revision: 7, is_final: true, can_edit: false, can_submit: false, can_review: true, can_approve: true }} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "审核验收" }));
  expect(await screen.findByText("通过后将结束项目「验收项目」，财务事项继续处理。")).toBeInTheDocument();
});

it.each([true, false])("V2 review exposes only the individual allowed decision (approve=%s)", async (approve) => {
  render(<AppProviders><AcceptanceReview submitReview={body => settlementApi.review(5, body)} batch={{ ...batch, can_edit: false, can_submit: false, can_review: true, can_approve: approve, can_return: !approve }} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "审核验收" }));
  expect(screen.queryByRole("button", { name: approve ? "退回验收" : "通过验收" })).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("审核意见"), { target: { value: "精确操作" } });
  fireEvent.click(screen.getByRole("button", { name: approve ? "通过验收" : "退回验收" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/review"), expect.objectContaining({ body: { version: 3, approve, reason: "精确操作", ...(approve ? { tax_basis: "EXCLUSIVE", tax_amount: null } : {}) } })));
});

it("edit-only V2 editor saves without exposing or invoking submission", async () => {
  render(<AppProviders><AcceptanceV2Editor batch={{ ...batch, can_submit: false }} projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "编辑批次" }));
  expect(screen.queryByRole("button", { name: "提交验收" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(patch).toHaveBeenCalledOnce());
  expect(post).not.toHaveBeenCalled();
});

it("create-only V2 editor creates a draft without a save-then-forbidden-submit", async () => {
  render(<AppProviders><AcceptanceV2Editor canSubmit={false} projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "新增验收批次" }));
  expect(screen.queryByRole("button", { name: "提交验收" })).not.toBeInTheDocument();
  await chooseStage();
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][0]).toBe("/api/v1/annotation-projects/acceptances");
});

it("does not submit when permission is revoked during asynchronous form validation", async () => {
  const view = render(<AppProviders><AcceptanceV2Editor batch={batch} projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "编辑批次" }));
  fireEvent.click(screen.getByRole("button", { name: "提交验收" }));
  view.rerender(<AppProviders><AcceptanceV2Editor batch={{ ...batch, can_submit: false }} projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  await act(async () => {});
  expect(post).not.toHaveBeenCalled();
  expect(patch).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", { name: "提交验收" })).not.toBeInTheDocument();
});

async function chooseStage() {
  fireEvent.mouseDown(screen.getByLabelText("验收类型"));
  fireEvent.click(await screen.findByText("阶段验收"));
}

function fillPeriod() {
  const start = screen.getByPlaceholderText("开始日期");
  fireEvent.change(start, { target: { value: "2026-10-01" } });
  fireEvent.keyDown(start, { key: "Enter", code: "Enter" });
  const end = screen.getByPlaceholderText("结束日期");
  fireEvent.change(end, { target: { value: "2026-10-07" } });
  fireEvent.keyDown(end, { key: "Enter", code: "Enter" });
  fireEvent.blur(end);
}

it("shows the real uploaded filename and blocks oversized evidence before upload", async () => {
  post.mockResolvedValue(ok({ file_id: 44, original_name: "验收依据.png", purpose: "EVIDENCE", size: 5, content_type: "image/png" }));
  render(<AppProviders><AcceptanceV2Editor batch={batch} projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "编辑批次" }));
  const input = screen.getAllByLabelText("上传受控文件")[0];
  fireEvent.change(input, { target: { files: [new File([new Uint8Array(2 * 1024 * 1024 + 1)], "large.png", { type: "image/png" })] } });
  expect(await screen.findByText("验收依据截图不能超过 2MB")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(input, { target: { files: [new File(["image"], "验收依据.png", { type: "image/png" })] } });
  expect(await screen.findByRole("button", { name: /验收依据.png/ })).toBeEnabled();
});

it("edits the compact form without sending hidden historical fields", async () => {
  render(<AppProviders><AcceptanceV2Editor batch={batch} projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "编辑批次" }));
  expect(screen.getByLabelText("验收类型")).toBeInTheDocument();
  expect(screen.queryByLabelText("批次名称")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("交付范围")).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("验收数据量"), { target: { value: "2000" } });
  fireEvent.click(screen.getByRole("button", { name: "提交验收" }));
  await waitFor(() => expect(patch).toHaveBeenCalled());
  const body = patch.mock.calls[0][1].body;
  expect(body).toMatchObject({ quantity_description: "2000", amount: "0.00", is_final: false, period_start: "2026-10-01", period_end: "2026-10-07" });
  expect(body).not.toHaveProperty("title");
  expect(body).not.toHaveProperty("delivery_scope");
  expect(body).not.toHaveProperty("material_url");
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/submit"), expect.objectContaining({ body: { version: 3 } })));
});

it.each([
  { incoming: batch, version: 4, quantity: "2000" },
  { incoming: { ...batch, version: 5, quantity_description: "3000", can_submit: false }, version: 5, quantity: "3000" },
])("reopens version $version after a failed submission with list version $incoming.version", async ({ incoming, version, quantity }) => {
  const saved = { ...batch, version: 4, quantity_description: "2000" };
  const changed = vi.fn();
  patch.mockResolvedValueOnce(ok(saved));
  post.mockResolvedValueOnce({ error: { detail: "提交未成功" }, response: new Response(null, { status: 422 }) });
  const editor = (row: Acceptance) => <AppProviders><ConfigProvider theme={{ token: { motion: false } }}>
    <AcceptanceV2Editor batch={row} projectId={12} onChanged={changed} onDenied={vi.fn()} />
  </ConfigProvider></AppProviders>;
  const view = render(editor(batch));
  fireEvent.click(screen.getByRole("button", { name: "编辑批次" }));
  fireEvent.change(screen.getByLabelText("验收数据量"), { target: { value: "2000" } });
  fireEvent.click(screen.getByRole("button", { name: "提交验收" }));
  await screen.findByText(/提交未成功/);
  expect(post).toHaveBeenCalledWith(expect.stringContaining("/submit"), expect.objectContaining({ body: { version: 4 } }));
  expect(changed).toHaveBeenCalledExactlyOnceWith(saved);
  expect(screen.getByText(/草稿已保存/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /关闭|Close/ }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  view.rerender(editor(incoming));
  fireEvent.click(screen.getByRole("button", { name: "编辑批次" }));
  expect(screen.getByLabelText("验收数据量")).toHaveValue(quantity);
  if (!incoming.can_submit) expect(screen.queryByRole("button", { name: "提交验收" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(patch).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({
    body: expect.objectContaining({ version, quantity_description: quantity }),
  })));
});

it("keeps the editor open for an in-place retry without saving the same edit twice", async () => {
  const changed = vi.fn();
  patch.mockResolvedValueOnce(ok({ ...batch, version: 4, quantity_description: "2000" }));
  post.mockResolvedValueOnce({ error: { detail: "提交未成功" }, response: new Response(null, { status: 422 }) })
    .mockResolvedValueOnce(ok({ ...batch, status: "SUBMITTED", version: 5 }));
  render(<AppProviders><AcceptanceTable items={[batch]} navigate={vi.fn()} onChanged={changed} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "编辑批次" }));
  const dialog = within(await screen.findByRole("dialog"));
  fireEvent.change(dialog.getByLabelText("验收数据量"), { target: { value: "2000" } });
  fireEvent.click(dialog.getByRole("button", { name: "提交验收" }));
  await dialog.findByText(/提交未成功/);
  expect(dialog.getByLabelText("验收数据量")).toHaveValue("2000");
  fireEvent.click(dialog.getByRole("button", { name: "提交验收" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post).toHaveBeenLastCalledWith(expect.stringContaining("/submit"), expect.objectContaining({ body: { version: 4 } }));
  expect(patch).toHaveBeenCalledOnce();
  expect(changed).toHaveBeenCalledOnce();
});

it("reviews from the acceptance page with version and a required return reason", async () => {
  render(<AppProviders><AcceptanceReview submitReview={body => settlementApi.review(5, body)} batch={{ ...batch, status: "SUBMITTED", can_edit: false, can_submit: false, can_review: true, can_approve: true, can_return: true }} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "审核验收" }));
  fireEvent.click(screen.getByRole("button", { name: "退回验收" }));
  await screen.findByText("请填写退回原因");
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("审核意见"), { target: { value: "补充材料" } });
  fireEvent.click(screen.getByRole("button", { name: "退回验收" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/review"), expect.objectContaining({ body: { version: 3, approve: false, reason: "补充材料" } })));
});

it("requires a screenshot and period for V2 submission, while allowing zero amount with default inclusive tax", async () => {
  render(<AppProviders><AcceptanceV2Editor projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "新增验收批次" }));
  expect(screen.getByLabelText("本批实际税额")).toHaveValue("0.00");
  fireEvent.change(screen.getByLabelText("验收金额"), { target: { value: "0" } });
  fireEvent.click(screen.getByRole("button", { name: "提交验收" }));
  expect(await screen.findByText("请选择验收类型")).toBeInTheDocument();
  expect(await screen.findByText("请填写本批数据起止时间")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  await chooseStage();
  fireEvent.mouseDown(screen.getByLabelText("原单是否含税"));
  fireEvent.click(await screen.findByText("原单不含税"));
  expect(screen.getByLabelText("本批实际税额")).toHaveValue("");
  fillPeriod();
  fireEvent.change(screen.getByLabelText("验收数据量"), { target: { value: "1000" } });
  fireEvent.click(screen.getByRole("button", { name: "提交验收" }));
  expect(await screen.findByText("请上传验收截图")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("creates a new batch after closing and reopening the new batch editor", async () => {
  render(<AppProviders><AcceptanceV2Editor projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "新增验收批次" }));
  await chooseStage();
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  fireEvent.click(screen.getByRole("button", { name: "新增验收批次" }));
  await chooseStage();
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[0][1].body.idempotency_key).toEqual(expect.any(String));
  expect(post.mock.calls[1][1].body.idempotency_key).not.toBe(post.mock.calls[0][1].body.idempotency_key);
  expect(patch).not.toHaveBeenCalled();
});

it("retries an unknown creation response with the same intention and preserves input", async () => {
  post.mockRejectedValueOnce(new Error("响应丢失")).mockResolvedValue(ok(batch));
  const changed = vi.fn();
  render(<AppProviders><AcceptanceV2Editor canSubmit={false} projectId={12} onChanged={changed} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "新增验收批次" }));
  await chooseStage();
  fireEvent.change(screen.getByLabelText("验收数据量"), { target: { value: "100" } });
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await screen.findByText("响应丢失");
  expect(screen.getByLabelText("验收数据量")).toHaveValue("100");
  expect(changed).not.toHaveBeenCalled();
  await waitFor(() => expect(screen.getByRole("button", { name: "保存草稿" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  const first = post.mock.calls[0][1].body;
  const retry = post.mock.calls[1][1].body;
  expect(first.idempotency_key).toEqual(expect.any(String));
  expect(retry).toEqual(first);
});

it("uses a new creation intention after content changes following a failed response", async () => {
  post.mockRejectedValueOnce(new Error("响应丢失")).mockResolvedValue(ok(batch));
  render(<AppProviders><AcceptanceV2Editor canSubmit={false} projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "新增验收批次" }));
  await chooseStage();
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await screen.findByText("响应丢失");
  fireEvent.change(screen.getByLabelText("验收数据量"), { target: { value: "200" } });
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body.quantity_description).toBe("200");
  expect(post.mock.calls[1][1].body.idempotency_key).toEqual(expect.any(String));
  expect(post.mock.calls[1][1].body.idempotency_key).not.toBe(post.mock.calls[0][1].body.idempotency_key);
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

it("supports pasting screenshots into the acceptance modal without mixing evidence and attachment fields", async () => {
  post.mockImplementation((_path: string, options: { body: { purpose: string } }) =>
    Promise.resolve(
      ok({
        file_id: options.body.purpose === "EVIDENCE" ? 51 : 52,
        original_name: options.body.purpose === "EVIDENCE" ? "evidence-paste.png" : "attachment-paste.png",
        purpose: options.body.purpose,
        size: 16,
        content_type: "image/png",
      }),
    ),
  );
  render(<AppProviders><AcceptanceV2Editor batch={batch} projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "编辑批次" }));

  const screenshot = new File(["png"], "image.png", { type: "image/png" });
  const clipboardData = {
    items: [{ kind: "file", type: "image/png", getAsFile: () => screenshot }],
    files: [screenshot],
    getData: () => "",
  };

  // Document-level screenshot paste targets primary EVIDENCE field by default
  fireEvent.paste(document, { clipboardData });
  expect(await screen.findByRole("button", { name: "evidence-paste.png" })).toBeEnabled();
  expect(post).toHaveBeenCalledTimes(1);
  expect(post.mock.calls[0][1].body.purpose).toBe("EVIDENCE");

  // Focusing the secondary ACCEPTANCE paste zone routes exclusively to ACCEPTANCE
  const attachmentZone = screen.getByLabelText("验收单粘贴区");
  attachmentZone.focus();
  fireEvent.paste(attachmentZone, { clipboardData });
  expect(await screen.findByRole("button", { name: "attachment-paste.png" })).toBeEnabled();
  expect(post).toHaveBeenCalledTimes(2);
  expect(post.mock.calls[1][1].body.purpose).toBe("ACCEPTANCE");
});


it.each(["-1", "0", "0.00", "-0.5", "100 条", "NaN", "1e3"])("rejects invalid acceptance quantity %s before saving", async (quantity) => {
  render(<AppProviders><AcceptanceV2Editor batch={batch} projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "编辑批次" }));
  fireEvent.change(screen.getByLabelText("验收数据量"), { target: { value: quantity } });
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  expect(await screen.findByText("验收数据量必须是大于 0 的数字")).toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();
  expect(post).not.toHaveBeenCalled();
});


it.each(["0.5", ".5", "0.00000000000001"])("accepts positive decimal quantity %s without rounding", async (quantity) => {
  render(<AppProviders><AcceptanceV2Editor batch={batch} projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "编辑批次" }));
  fireEvent.change(screen.getByLabelText("验收数据量"), { target: { value: quantity } });
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ body: expect.objectContaining({ quantity_description: quantity }) })));
});

it("preserves legacy quantity text but requires correction before an edit can be saved", async () => {
  render(<AppProviders><AcceptanceV2Editor batch={{ ...batch, quantity_description: "100 条" }} projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "编辑批次" }));
  expect(screen.getByLabelText("验收数据量")).toHaveValue("100 条");
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  expect(await screen.findByText("验收数据量必须是大于 0 的数字")).toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();
});

it("review modal contains current evidence context and submits adjusted dates", async () => {
  render(<AppProviders><AcceptanceReview submitReview={body => settlementApi.review(5, body)} batch={{ ...batch, revisions: [], can_edit: false, can_submit: false, can_review: true, can_approve: true, can_return: true }} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "审核验收" }));
  expect(screen.getByText("一期数据")).toBeInTheDocument();
  fillDateInput(screen.getByLabelText("审核调整结束日期"), "2026-10-09");
  fireEvent.click(screen.getByRole("button", { name: "通过验收" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/review"), expect.objectContaining({ body: { version: 3, approve: true, reason: "", tax_basis: "EXCLUSIVE", tax_amount: null, period_start: "2026-10-01", period_end: "2026-10-09" } })));
});

const pending: Acceptance = {
  ...batch, status: "SUBMITTED", flow_revision: 7, project_status: "OPERATING", amount: "100.00",
  can_edit: false, can_submit: false, can_review: true, can_approve: true, can_return: true, review_todo_id: 73,
};

function renderApproval(row: Acceptance) {
  const changed = vi.fn();
  const select = vi.fn();
  const navigate = vi.fn();
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}>
    <AcceptanceTable items={[row]} navigate={navigate} onSelect={select} onChanged={changed} onDenied={vi.fn()} />
  </ConfigProvider></AppProviders>);
  const open = () => fireEvent.click(screen.getByRole("button", { name: "通过" }));
  return { changed, select, navigate, open };
}

it("keeps the original review link for returns alongside inline approval", () => {
  const { navigate } = renderApproval(pending);
  expect(screen.getByRole("button", { name: "通过" })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "审核验收" }));
  expect(navigate).toHaveBeenCalledWith("/todos/73");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("discards cancelled edits and approves the displayed task with adjusted values, refreshing both list and todos", async () => {
  const todoChanged = vi.fn();
  const { changed, select, open } = renderApproval({ ...pending, quantity_description: "1200.5", amount: "3600.00" });
  open();
  const modal = within(screen.getByRole("dialog"));
  await waitFor(() => expect(modal.getByText("第 1 批")).toBeVisible());
  expect(modal.getByText("阶段验收")).toBeVisible();
  expect(modal.getByText("1200.5")).toBeVisible();
  expect(modal.getByText("3600.00")).toBeVisible();
  expect(modal.getByRole("button", { name: "查看截图" })).toBeVisible();
  expect(modal.queryByRole("button", { name: "退回验收" })).not.toBeInTheDocument();
  fillDateInput(modal.getByLabelText("审核调整开始日期"), "2026-10-02");
  fireEvent.change(modal.getByLabelText("本批实际税额"), { target: { value: "90" } });
  fireEvent.click(modal.getByRole("button", { name: /取\s*消/ }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
  expect(changed).not.toHaveBeenCalled();
  open();
  expect(screen.getByLabelText("审核调整开始日期")).toHaveValue("2026-10-01");
  expect(screen.getByLabelText("本批实际税额")).toHaveValue("");
  fillDateInput(screen.getByLabelText("审核调整开始日期"), "2026-10-03");
  fireEvent.change(screen.getByLabelText("本批实际税额"), { target: { value: "55.00" } });
  fireEvent.change(screen.getByLabelText("审核意见"), { target: { value: " 已核对 " } });
  window.addEventListener(TODO_CHANGED, todoChanged, { once: true });
  fireEvent.click(screen.getByRole("button", { name: "通过验收" }));
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  expect(todoChanged).toHaveBeenCalledOnce();
  expect(select).not.toHaveBeenCalled();
  expect(post).toHaveBeenCalledExactlyOnceWith("/api/v1/annotation-projects/acceptances/{acceptance_id}/review", {
    params: { path: { acceptance_id: 5 } },
    body: { task_id: 73, version: 3, approve: true, reason: "已核对", tax_basis: "EXCLUSIVE", tax_amount: "55.00", period_start: "2026-10-03", period_end: "2026-10-07" },
  });
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
});

it.each(["OPERATING", "CLOSED"])("only warns about closing an open project during final approval (%s)", async status => {
  renderApproval({ ...pending, is_final: true, project_status: status }).open();
  const modal = within(screen.getByRole("dialog"));
  await waitFor(() => expect(modal.getByText("最终验收")).toBeVisible());
  if (status === "CLOSED") expect(modal.queryByText(/结束项目/)).not.toBeInTheDocument();
  else expect(modal.getByText(/将结束项目「验收项目」/)).toBeVisible();
});

it.each([
  { tax_basis: "INCLUSIVE", amount: "100.00", invalid: "100", error: "本批实际税额须大于等于零且小于原单金额", valid: "0" },
  { tax_basis: "INCLUSIVE", amount: "0.00", invalid: "1", error: "零元含税验收的实际税额须为 0", valid: "0" },
  { tax_basis: "EXCLUSIVE", amount: "100.00", invalid: "101", error: "本批实际税额不能超过原单验收金额", valid: "100" },
] as const)("keeps invalid $tax_basis tax on $amount editable without sending it", async ({ tax_basis, amount, invalid, error, valid }) => {
  renderApproval({ ...pending, tax_basis, amount, tax_amount: "0.00" }).open();
  const submit = screen.getByRole("button", { name: "通过验收" });
  const tax = screen.getByLabelText("本批实际税额");
  if (tax_basis === "INCLUSIVE") {
    fireEvent.change(tax, { target: { value: "" } });
    fireEvent.click(submit);
    await waitFor(() => expect(screen.getByText("请填写实际税额")).toBeVisible());
  }
  fireEvent.change(tax, { target: { value: invalid } });
  fireEvent.click(submit);
  await waitFor(() => expect(screen.getByText(error)).toBeVisible());
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(tax, { target: { value: valid } });
  fireEvent.click(submit);
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/review"), expect.objectContaining({ body: expect.objectContaining({ tax_basis, tax_amount: valid }) })));
});

it("blocks reversed dates and reloads after a stale task without retrying the approval", async () => {
  post.mockResolvedValueOnce({ error: { detail: "该验收已处理，请刷新查看最新结果" }, response: new Response(null, { status: 409 }) });
  const { changed, open } = renderApproval(pending);
  open();
  const submit = screen.getByRole("button", { name: "通过验收" });
  fillDateInput(screen.getByLabelText("审核调整结束日期"), "2026-09-30");
  fireEvent.click(submit);
  await waitFor(() => expect(screen.getByText("结束日期不能早于开始日期")).toBeVisible());
  expect(post).not.toHaveBeenCalled();
  fillDateInput(screen.getByLabelText("审核调整结束日期"), "2026-10-02");
  fireEvent.click(submit);
  await waitFor(() => expect(screen.getByText("该验收已处理，请刷新查看最新结果")).toBeVisible());
  expect(changed).not.toHaveBeenCalled();
  expect(submit).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "刷新数据" }));
  expect(changed).toHaveBeenCalledOnce();
  expect(post).toHaveBeenCalledOnce();
});

it("keeps V2 review unavailable when no assigned review todo is returned", () => {
  render(<AppProviders><AcceptanceV2Actions batch={{ ...batch, can_review: true }} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(screen.queryByRole("button", { name: "审核验收" })).not.toBeInTheDocument();
});

it("requires a todo review callback before exposing decision controls", () => {
  render(<AppProviders><AcceptanceReview batch={{ ...batch, can_review: true }} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(screen.queryByRole("button", { name: "审核验收" })).not.toBeInTheDocument();
});

it("defaults V2 creation to tax-inclusive, auto-calculates on amount change, allows manual override and recalculation", async () => {
  render(<AppProviders><AcceptanceV2Editor canSubmit={false} projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "新增验收批次" }));
  expect(screen.getByText("原单含税")).toBeInTheDocument();
  expect(screen.getByLabelText("本批实际税额")).toHaveValue("0.00");
  expect(screen.getByText(/计算口径：验收金额 ÷ 1\.06 × 0\.06/)).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("验收金额"), { target: { value: "106000" } });
  expect(screen.getByLabelText("本批实际税额")).toHaveValue("6000.00");
  expect(screen.getByText(/当前口径测算：6000\.00 元/)).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("验收金额"), { target: { value: "100" } });
  expect(screen.getByLabelText("本批实际税额")).toHaveValue("5.66");

  fireEvent.change(screen.getByLabelText("本批实际税额"), { target: { value: "5.00" } });
  expect(screen.getByLabelText("本批实际税额")).toHaveValue("5.00");
  const recalcButton = await screen.findByRole("button", { name: "按口径重算" });
  fireEvent.click(recalcButton);
  expect(screen.getByLabelText("本批实际税额")).toHaveValue("5.66");

  fireEvent.change(screen.getByLabelText("本批实际税额"), { target: { value: "5.00" } });
  await chooseStage();
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/acceptances",
    expect.objectContaining({ body: expect.objectContaining({ amount: "100", tax_basis: "INCLUSIVE", tax_amount: "5.00" }) }),
  ));
});

it("blocks invalid inclusive tax amounts on the frontend before saving", async () => {
  render(<AppProviders><AcceptanceV2Editor canSubmit={false} projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "新增验收批次" }));
  await chooseStage();

  fireEvent.change(screen.getByLabelText("本批实际税额"), { target: { value: "0.01" } });
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  expect(await screen.findByText("零元含税验收的实际税额须为 0")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();

  fireEvent.change(screen.getByLabelText("验收金额"), { target: { value: "100" } });
  fireEvent.change(screen.getByLabelText("本批实际税额"), { target: { value: "100" } });
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  expect(await screen.findByText("本批实际税额须大于等于零且小于原单金额")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("clears auto-calculated tax when switching to exclusive, allows empty or manual tax, and does not overwrite on amount change", async () => {
  render(<AppProviders><AcceptanceV2Editor canSubmit={false} projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "新增验收批次" }));
  await chooseStage();
  fireEvent.change(screen.getByLabelText("验收金额"), { target: { value: "106000" } });
  expect(screen.getByLabelText("本批实际税额")).toHaveValue("6000.00");

  fireEvent.mouseDown(screen.getByLabelText("原单是否含税"));
  fireEvent.click(await screen.findByText("原单不含税"));
  expect(screen.getByLabelText("本批实际税额")).toBeInTheDocument();
  expect(screen.getByLabelText("本批实际税额")).toHaveAttribute("placeholder", "选填，可留空或手动填写");
  expect(screen.getByLabelText("本批实际税额")).toHaveValue("");

  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/acceptances",
    expect.objectContaining({ body: expect.objectContaining({ amount: "106000", tax_basis: "EXCLUSIVE", tax_amount: null }) }),
  ));

  fireEvent.click(screen.getByRole("button", { name: "新增验收批次" }));
  await chooseStage();
  fireEvent.mouseDown(screen.getByLabelText("原单是否含税"));
  fireEvent.click(await screen.findByText("原单不含税"));
  fireEvent.change(screen.getByLabelText("本批实际税额"), { target: { value: "6000.00" } });
  fireEvent.change(screen.getByLabelText("验收金额"), { target: { value: "120000" } });
  expect(screen.getByLabelText("本批实际税额")).toHaveValue("6000.00");
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(post).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/acceptances",
    expect.objectContaining({ body: expect.objectContaining({ amount: "120000", tax_basis: "EXCLUSIVE", tax_amount: "6000.00" }) }),
  ));
});

it("preserves existing saved manual inclusive or exclusive tax when opening edit modal", () => {
  const { unmount } = render(<AppProviders><AcceptanceV2Editor batch={{ ...batch, amount: "106000.00", tax_basis: "INCLUSIVE", tax_amount: "5500.00" }} projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "编辑批次" }));
  expect(screen.getByLabelText("本批实际税额")).toHaveValue("5500.00");
  expect(screen.getByRole("button", { name: "按口径重算" })).toBeInTheDocument();
  unmount();

  render(<AppProviders><AcceptanceV2Editor batch={{ ...batch, amount: "100000.00", tax_basis: "EXCLUSIVE", tax_amount: "3200.00" }} projectId={12} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "编辑批次" }));
  expect(screen.getByLabelText("本批实际税额")).toHaveValue("3200.00");
});

it("defaults legacy untaxed review modal to inclusive with auto-calculation and displays exclusive manual tax in review context", async () => {
  const legacyBatch: Acceptance = { ...batch, amount: "106000.00", tax_basis: null, tax_amount: null, can_edit: false, can_submit: false, can_review: true, can_approve: true, can_return: true };
  render(<AppProviders><AcceptanceReview submitReview={body => settlementApi.review(5, body)} batch={legacyBatch} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "审核验收" }));
  expect(await screen.findByLabelText("本批实际税额")).toHaveValue("6000.00");

  fireEvent.mouseDown(screen.getByLabelText("原单是否含税"));
  fireEvent.click(await screen.findByText("原单不含税"));
  expect(screen.getByLabelText("本批实际税额")).toHaveValue("");
  fireEvent.change(screen.getByLabelText("本批实际税额"), { target: { value: "4200.00" } });
  fireEvent.click(screen.getByRole("button", { name: "通过验收" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    expect.stringContaining("/review"),
    expect.objectContaining({ body: expect.objectContaining({ approve: true, tax_basis: "EXCLUSIVE", tax_amount: "4200.00" }) }),
  ));

  render(<AppProviders><AcceptanceReviewContext batch={{ ...batch, tax_basis: "EXCLUSIVE", tax_amount: "6000.00" }} /></AppProviders>);
  expect(screen.getByText("原单不含税，税额 6000.00 元")).toBeInTheDocument();
});
