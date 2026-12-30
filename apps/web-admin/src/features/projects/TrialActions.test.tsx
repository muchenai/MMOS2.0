import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { trialFixture } from "../../test/fixtures";
import { TrialActions } from "./TrialActions";
import { useMutation } from "./useResource";
import { TODO_CHANGED } from "../todos/api";

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { POST: post } }));
const activeTrial = { ...trialFixture, can_record_result: true, can_record_failure: true, can_record_failure_review: true,
  can_correct_result: true, can_correct_failure: true };
function Actions({ trial = activeTrial }: { trial?: typeof activeTrial }) {
  return <ConfigProvider theme={{ token: { motion: false } }}><TrialActions trial={trial} onChanged={vi.fn()} mutation={useMutation()} /></ConfigProvider>;
}
const fillReview = (reason = "样本不足", content = "增加预检") => {
  fireEvent.change(screen.getByRole("textbox", { name: "试标失败原因" }), { target: { value: reason } });
  fireEvent.change(screen.getByRole("textbox", { name: "失败复盘内容" }), { target: { value: content } });
};
beforeEach(() => {
  vi.resetAllMocks();
  post.mockResolvedValue({ data: trialFixture, response: new Response() });
});

it.each([false, true])("keeps results blocked without an output reminder (can configure: %s)", (canConfigureOutput) => {
  render(<Actions trial={{ ...activeTrial, flow_revision: 7, output_binding_required: true, output_binding_valid: false, can_configure_output: canConfigureOutput }} />);
  expect(screen.getByRole("button", { name: "试标成功" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "试标失败" })).toBeDisabled();
  expect(screen.queryByText("请先上传并绑定产出表")).not.toBeInTheDocument();
  expect(screen.queryByText("预览或选择来源后仍需保存，保存成功才可登记结果。")).not.toBeInTheDocument();
  expect(screen.queryByText("当前账号没有产出来源维护权限，请联系管理员授权。")).not.toBeInTheDocument();
});

it("cancels a failure without recording a result", async () => {
  render(<Actions />);
  fireEvent.click(screen.getByRole("button", { name: "试标失败" }));
  const dialog = await screen.findByRole("dialog", { name: "提交失败复盘" });
  fillReview();
  fireEvent.click(within(dialog).getByRole("button", { name: /取\s*消/ }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "试标失败" }));
  expect(await screen.findByRole("textbox", { name: "试标失败原因" })).toHaveValue("");
});

async function chooseReason(label: string) {
  fireEvent.mouseDown(await screen.findByRole("combobox", { name: "试标失败原因" }));
  fireEvent.click(await screen.findByText(label));
}

it("separates delegated review from both registration actions", () => {
  const trial = {
    ...activeTrial, flow_revision: 7, can_record_result: false, can_record_failure: false,
    can_record_failure_review: false, can_complete_retrospective: false,
  };
  const { rerender } = render(<Actions trial={trial} />);
  expect(screen.queryByRole("button", { name: "试标成功" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "试标失败" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "补交复盘" })).not.toBeInTheDocument();
  rerender(<Actions trial={{ ...trial, failure_flow: "DIRECT", failure_category: "INTERNAL_NEED_REVIEW", can_complete_retrospective: true }} />);
  expect(screen.getByRole("button", { name: "补交复盘" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: "试标成功" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "试标失败" })).not.toBeInTheDocument();
});

it("lets PMO supply an optional review link on initial registration without follow-up review access", async () => {
  render(<Actions trial={{ ...activeTrial, flow_revision: 7, can_complete_retrospective: false }} />);
  expect(screen.getByRole("button", { name: "试标成功" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "试标失败" }));
  await chooseReason("人员能力不匹配");
  expect(screen.getByLabelText("责任方")).toBeInTheDocument();
  fireEvent.change(await screen.findByLabelText("复盘资料链接"), { target: { value: "https://example.com/review" } });
  fireEvent.click(screen.getByRole("button", { name: "登记失败" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/trials/{trial_id}/result",
    expect.objectContaining({ body: expect.objectContaining({ result: "FAILURE", failure_reason_code: "SELF_PERSONNEL_MISMATCH", responsibility_code: "HR_RECRUITMENT", material_url: "https://example.com/review" }) }),
  ));
});

it.each([["", "增加预检"], ["样本不足", ""], ["   ", "\n\t"]])(
  "blocks failure submission with blank required fields (%j, %j)", async (reason, content) => {
    render(<Actions />);
    fireEvent.click(screen.getByRole("button", { name: "试标失败" }));
    await screen.findByRole("dialog", { name: "提交失败复盘" });
    fillReview(reason, content);
    fireEvent.click(screen.getByRole("button", { name: "提交并结束项目" }));
    await screen.findByText(reason.trim() ? "请填写失败复盘内容" : "请填写试标失败原因");
    expect(post).not.toHaveBeenCalled();
  },
);

it("sends one failure result request containing the full review", async () => {
  render(<Actions />);
  fireEvent.click(screen.getByRole("button", { name: "试标失败" }));
  await screen.findByRole("dialog", { name: "提交失败复盘" });
  expect(post).not.toHaveBeenCalled();
  fillReview("  样本不足  ", "  增加预检  ");
  fireEvent.change(screen.getByRole("textbox", { name: "复盘资料链接" }), { target: { value: "https://example.com/review" } });
  fireEvent.click(screen.getByRole("button", { name: "提交并结束项目" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/trials/{trial_id}/result", {
    params: { path: { trial_id: 1 } }, body: {
      version: 1, result: "FAILURE", failure_reason: "样本不足",
      failure_reason_code: "", responsibility_code: "", failure_description: "", evidence_text: "", evidence_url: "", retrospective_content: "增加预检",
      lessons_learned: "", improvement_actions: "", material_url: "https://example.com/review",
    },
  });
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
});

it("blocks a failure when its permission is revoked while the form is open", async () => {
  const { rerender } = render(<Actions />);
  fireEvent.click(screen.getByRole("button", { name: "试标失败" }));
  await screen.findByRole("dialog", { name: "提交失败复盘" });
  fillReview();
  rerender(<Actions trial={{ ...activeTrial, can_record_failure: false }} />);
  expect(screen.getByRole("button", { name: "提交并结束项目" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "提交并结束项目" }));
  expect(post).not.toHaveBeenCalled();
});

it("keeps the failure form locked while its request is pending", async () => {
  let finish: (() => void) | undefined;
  post.mockImplementation(() => new Promise(resolve => { finish = () => resolve({ data: trialFixture, response: new Response() }); }));
  render(<Actions />);
  fireEvent.click(screen.getByRole("button", { name: "试标失败" }));
  await screen.findByRole("dialog", { name: "提交失败复盘" });
  fillReview();
  fireEvent.click(screen.getByRole("button", { name: "提交并结束项目" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(screen.getByRole("textbox", { name: "试标失败原因" })).toBeDisabled();
  expect(screen.getByRole("button", { name: /取\s*消/ })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: /取\s*消/ }));
  const wrap = screen.getByRole("dialog").closest(".ant-modal-wrap");
  if (!wrap) throw new Error("Missing modal wrap");
  fireEvent.click(wrap);
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  await act(async () => finish?.());
});

it.each(["javascript:alert(1)", "ftp://example.com/review", "not-a-url"])(
  "rejects an unsafe optional review URL %s", async (url) => {
    render(<Actions />);
    fireEvent.click(screen.getByRole("button", { name: "试标失败" }));
    await screen.findByRole("dialog", { name: "提交失败复盘" });
    fillReview();
    fireEvent.change(screen.getByRole("textbox", { name: "复盘资料链接" }), { target: { value: url } });
    fireEvent.click(screen.getByRole("button", { name: "提交并结束项目" }));
    await screen.findByText("请输入有效的 HTTP(S) 链接");
    expect(post).not.toHaveBeenCalled();
  },
);

it("no longer offers result correction even when the server grants it", () => {
  render(<Actions />);
  expect(screen.queryByRole("button", { name: "更正试标结果" })).not.toBeInTheDocument();
  expect(screen.queryByRole("combobox", { name: "更正后结果" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "试标成功" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "试标失败" })).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});


it("revision7 accepts reason first without a mandatory retrospective body or ending the project", async () => {
  const changed = vi.fn();
  window.addEventListener(TODO_CHANGED, changed, { once: true });
  render(<Actions trial={{ ...activeTrial, flow_revision: 7, responsibility: "" }} />);
  fireEvent.click(screen.getByRole("button", { name: "试标失败" }));
  await chooseReason("质量未达标");
  expect(screen.queryByLabelText("失败复盘内容")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "提交并结束项目" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "登记失败" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/trials/{trial_id}/result",
    expect.objectContaining({ body: expect.objectContaining({ result: "FAILURE", failure_reason_code: "SELF_QUALITY_FAIL", responsibility_code: "DELIVERY" }) }),
  ));
  await waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
});

it("keeps external evidence separate from review and validates the other reason", async () => {
  render(<Actions trial={{ ...activeTrial, flow_revision: 7, can_record_failure_review: false }} />);
  fireEvent.click(screen.getByRole("button", { name: "试标失败" }));
  await chooseReason("其他外部原因");
  expect(await screen.findByLabelText("佐证链接")).toBeVisible();
  expect(screen.queryByLabelText("复盘资料链接")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "登记失败" }));
  await screen.findByText("请填写此项");
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("补充说明"), { target: { value: "客户对应业务暂停" } });
  fireEvent.change(screen.getByLabelText("佐证链接"), { target: { value: "ftp://example.com/notice" } });
  fireEvent.click(screen.getByRole("button", { name: "登记失败" }));
  await screen.findByText("仅支持 HTTP(S) 链接");
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("佐证链接"), { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: "登记失败" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/result"),
    expect.objectContaining({ body: expect.objectContaining({
      failure_reason_code: "OTHER_EXTERNAL", responsibility_code: "CLIENT", material_url: "",
      failure_description: "客户对应业务暂停",
    }) })));
});

it("still requires a review link to complete an internal failure", async () => {
  render(<Actions trial={{ ...activeTrial, flow_revision: 7, failure_flow: "FULL",
    can_record_result: false, can_record_failure: false, status: "RETROSPECTIVE",
    failure_category: "INTERNAL_NEED_REVIEW", can_complete_retrospective: true }} />);
  fireEvent.click(screen.getByRole("button", { name: "补交复盘" }));
  const dialog = within(await screen.findByRole("dialog", { name: "补交复盘" }));
  fireEvent.click(dialog.getByRole("button", { name: "补交复盘" }));
  await screen.findByText("请填写此项");
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(dialog.getByLabelText("复盘资料链接"), { target: { value: "https://example.com/bad link" } });
  fireEvent.click(dialog.getByRole("button", { name: "补交复盘" }));
  await dialog.findByText("请输入有效的 HTTP(S) 链接");
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(dialog.getByLabelText("复盘资料链接"), { target: { value: "https://example.com/review" } });
  fireEvent.click(dialog.getByRole("button", { name: "补交复盘" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/retrospective/complete"),
    expect.objectContaining({ body: expect.objectContaining({
      material_url: "https://example.com/review", version: 1,
    }) })));
});

it.each([
  ["BEFORE_START", "正常报价"],
  ["DEFERRED_BEFORE_ACCEPTANCE", "延迟报价"],
  ["", "—"],
])("shows the read-only quotation timing %j before PMO confirms success", async (quotation_timing, label) => {
  render(<Actions trial={{ ...activeTrial, flow_revision: 7, quotation_timing }} />);
  expect(screen.queryByRole("button", { name: "试标通过" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "试标成功" }));
  expect(await screen.findByText("确认试标成功？")).toBeInTheDocument();
  expect(screen.getByText(`报价时点：${label}`)).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "确认成功" }));
  await waitFor(() => expect(post).toHaveBeenCalledExactlyOnceWith("/api/v1/annotation-projects/trials/{trial_id}/result",
    expect.objectContaining({ body: expect.objectContaining({ result: "SUCCESS", version: 1 }) })));
});

const legacyReview = { ...activeTrial, flow_revision: 7, failure_flow: "", status: "RETROSPECTIVE", result: "FAILURE",
  project_status: "RETROSPECTIVE", can_record_result: false, can_record_failure: false, can_record_failure_review: false,
  can_complete_retrospective: true, failure_reason: "准确率未达标", responsibility: "项目交付组" };

it("shows recorded legacy review facts read-only and submits only the review material", async () => {
  render(<Actions trial={legacyReview} />);
  fireEvent.click(screen.getByRole("button", { name: "提交失败复盘" }));
  const dialog = within(await screen.findByRole("dialog", { name: "提交失败复盘" }));
  expect(dialog.getByText("准确率未达标")).toBeInTheDocument();
  expect(dialog.getByText("项目交付组")).toBeInTheDocument();
  expect(dialog.queryByRole("textbox", { name: "试标失败原因" })).not.toBeInTheDocument();
  expect(dialog.queryByRole("textbox", { name: "责任方" })).not.toBeInTheDocument();
  fireEvent.change(dialog.getByRole("textbox", { name: "复盘资料链接" }), { target: { value: "https://example.com/review" } });
  fireEvent.click(dialog.getByRole("button", { name: "保存复盘信息" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/trials/{trial_id}/retrospective/complete", {
    params: { path: { trial_id: 1 } },
    body: { version: 1, retrospective_content: "", material_url: "https://example.com/review", idempotency_key: expect.any(String) },
  });
});

it("lets a legacy review fill a blank responsibility while the recorded reason stays read-only", async () => {
  render(<Actions trial={{ ...legacyReview, responsibility: "" }} />);
  fireEvent.click(screen.getByRole("button", { name: "提交失败复盘" }));
  const dialog = within(await screen.findByRole("dialog", { name: "提交失败复盘" }));
  expect(dialog.queryByRole("textbox", { name: "试标失败原因" })).not.toBeInTheDocument();
  fireEvent.change(dialog.getByRole("textbox", { name: "责任方" }), { target: { value: " 交付组 " } });
  fireEvent.click(dialog.getByRole("button", { name: "保存复盘信息" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  const body = post.mock.calls[0][1].body;
  expect(body).toMatchObject({ responsibility: "交付组", material_url: "" });
  expect(body).not.toHaveProperty("failure_reason");
});

it("keeps a pre-revision-7 recorded reason read-only while the review content is completed", async () => {
  render(<Actions trial={{ ...legacyReview, flow_revision: 1, responsibility: "", failure_reason: "样本问题" }} />);
  fireEvent.click(screen.getByRole("button", { name: "提交失败复盘" }));
  const dialog = within(await screen.findByRole("dialog", { name: "提交失败复盘" }));
  expect(dialog.getByText("样本问题")).toBeInTheDocument();
  expect(dialog.queryByRole("textbox", { name: "试标失败原因" })).not.toBeInTheDocument();
  expect(dialog.queryByRole("textbox", { name: "责任方" })).not.toBeInTheDocument();
  fireEvent.click(dialog.getByRole("button", { name: "提交并结束项目" }));
  await screen.findByText("请填写失败复盘内容");
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(dialog.getByRole("textbox", { name: "失败复盘内容" }), { target: { value: "增加预检" } });
  fireEvent.click(dialog.getByRole("button", { name: "提交并结束项目" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post.mock.calls[0][1].body).toEqual({ version: 1, retrospective_content: "增加预检", material_url: "" });
});
