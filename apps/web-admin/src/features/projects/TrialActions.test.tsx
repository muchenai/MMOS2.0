import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { trialFixture } from "../../test/fixtures";
import { TrialActions } from "./TrialActions";
import { useMutation } from "./useResource";

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { POST: post } }));
const activeTrial = { ...trialFixture, can_record_result: true, can_record_failure: true,
  can_correct_result: true, can_correct_failure: true };
function Actions({ trial = activeTrial }: { trial?: typeof activeTrial }) {
  return <ConfigProvider theme={{ token: { motion: false } }}><TrialActions trial={trial} onChanged={vi.fn()} mutation={useMutation()} /></ConfigProvider>;
}
const fillReview = (reason = "样本不足", content = "增加预检") => {
  fireEvent.change(screen.getByRole("textbox", { name: "试标失败原因" }), { target: { value: reason } });
  fireEvent.change(screen.getByRole("textbox", { name: "失败复盘内容" }), { target: { value: content } });
};
const selectFailureCorrection = async () => {
  fireEvent.click(screen.getByRole("button", { name: "更正试标结果" }));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "更正后结果" }));
  fireEvent.click(await screen.findByRole("option", { name: "失败" }));
  fireEvent.change(screen.getByRole("textbox", { name: "更正原因" }), { target: { value: "复核结果" } });
};
beforeEach(() => {
  vi.resetAllMocks();
  post.mockResolvedValue({ data: trialFixture, response: new Response() });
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
      version: 1, result: "FAILURE", failure_reason: "样本不足", retrospective_content: "增加预检",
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

it("requires failure reason and retrospective before correcting to failure", async () => {
  render(<Actions />);
  await selectFailureCorrection();
  fireEvent.click(screen.getByRole("button", { name: "确认更正" }));
  await screen.findByText("请填写试标失败原因");
  await screen.findByText("请填写失败复盘内容");
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox", { name: "失败原因" }), { target: { value: "   " } });
  fireEvent.change(screen.getByRole("textbox", { name: "失败复盘内容" }), { target: { value: "\n\t" } });
  fireEvent.click(screen.getByRole("button", { name: "确认更正" }));
  await screen.findByText("请填写试标失败原因");
  await screen.findByText("请填写失败复盘内容");
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox", { name: "失败原因" }), { target: { value: "  样本不足  " } });
  fireEvent.change(screen.getByRole("textbox", { name: "失败复盘内容" }), { target: { value: "  增加预检  " } });
  fireEvent.change(screen.getByRole("textbox", { name: "材料链接" }), { target: { value: "ftp://example.com/review" } });
  fireEvent.click(screen.getByRole("button", { name: "确认更正" }));
  await screen.findByText("请输入有效的 HTTP(S) 链接");
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox", { name: "材料链接" }), { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: "确认更正" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/trials/{trial_id}/correction", expect.objectContaining({ body: expect.objectContaining({
    version: 1, result: "FAILURE", reason: "复核结果", failure_reason: "样本不足", retrospective_content: "增加预检", material_url: "",
  }) }));
});

it("disables failure correction without the permission to complete a review", async () => {
  render(<Actions trial={{ ...activeTrial, can_correct_failure: false }} />);
  fireEvent.click(screen.getByRole("button", { name: "更正试标结果" }));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "更正后结果" }));
  const failure = await screen.findByRole("option", { name: "失败" });
  expect(failure).toHaveAttribute("aria-disabled", "true");
});

it("rechecks correction permission after failure has been selected", async () => {
  const { rerender } = render(<Actions />);
  await selectFailureCorrection();
  fireEvent.change(screen.getByRole("textbox", { name: "失败原因" }), { target: { value: "样本不足" } });
  fireEvent.change(screen.getByRole("textbox", { name: "失败复盘内容" }), { target: { value: "增加预检" } });
  rerender(<Actions trial={{ ...activeTrial, can_correct_failure: false }} />);
  expect(screen.getByRole("button", { name: "确认更正" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "确认更正" }));
  expect(post).not.toHaveBeenCalled();
});

it("keeps success correction available without failure review permission", async () => {
  render(<Actions trial={{ ...activeTrial, can_correct_failure: false }} />);
  fireEvent.click(screen.getByRole("button", { name: "更正试标结果" }));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "更正后结果" }));
  fireEvent.click(await screen.findByRole("option", { name: "通过" }));
  fireEvent.change(screen.getByRole("textbox", { name: "更正原因" }), { target: { value: "复核通过" } });
  fireEvent.click(screen.getByRole("button", { name: "确认更正" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/trials/{trial_id}/correction", expect.objectContaining({ body: expect.objectContaining({
    result: "SUCCESS", reason: "复核通过", failure_reason: "", retrospective_content: "",
  }) }));
});
