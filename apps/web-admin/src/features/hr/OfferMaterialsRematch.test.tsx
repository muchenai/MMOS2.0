import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { clearAllPersistedPageStates } from "../../shared/navigation/pageStateStore";
import { ApiError, type Schema } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { OfferMaterialsPage } from "./OfferMaterialsPage";
import { hrApi } from "./api";

const load = vi.spyOn(hrApi, "materialSubmissions");
const issueManualLink = vi.spyOn(hrApi, "issueManualOnboardingMaterialLink");
const retry = vi.spyOn(hrApi, "retryMaterialMatchResult");
const row = (id: number, missing = false): Schema["MaterialReviewRow"] => ({
  id, source_key: "测试资料-" + id, recruitment_number: missing ? "" : "R-" + id,
  submitted_at: "2026-11-19T01:00:00Z", match_status: missing ? "REVIEW" : "PENDING",
  match_issue: missing ? "missing_number" : "", has_registered_binding: false, can_delete: false,
  material_check: missing ? { state: "INCOMPLETE", missing_fields: ["银行卡附件（正反面 PDF）"] } : { state: "COMPLETE", missing_fields: [] },
});
const result = (id: number, reason: string, changed = false): Schema["MaterialMatchResult"] => ({
  intake_id: id, reason, changed, match_status: reason === "matched" ? "MATCHED" :
    reason === "missing_number" ? "REVIEW" : "PENDING", match_issue: reason === "missing_number" ? reason : "",
});
const rows = [row(2), row(3, true)];
function open() { return render(<AppProviders><OfferMaterialsPage canReview canIssue={false} /></AppProviders>); }
function button(id: number) {
  return within(screen.getByText("测试资料-" + id).closest("tr")!).getByRole("button", { name: /重新核对关联/ });
}
function deferred() {
  let resolve!: (value: Schema["MaterialMatchResult"]) => void;
  const promise = new Promise<Schema["MaterialMatchResult"]>(yes => { resolve = yes; });
  return { promise, resolve };
}

it("shows the submitted identity, employee number and account association in the roster", async () => {
  load.mockResolvedValue({ count: 1, offer_sync_available: true, items: [{ ...row(2), name: "合成新人", phone: "13800000000", employee_no: "MCE00003106", enterprise_account_linked: true }] });
  open();
  const identityRow = (await screen.findByText("合成新人")).closest("tr")!;
  expect(within(identityRow).getByText("13800000000")).toBeVisible();
  expect(within(identityRow).getByText("MCE00003106")).toBeVisible();
  expect(within(identityRow).getByText("已关联")).toBeVisible();
});
beforeEach(() => {
  clearAllPersistedPageStates();
  load.mockReset().mockResolvedValue({ count: 2, offer_sync_available: true, items: rows });
  issueManualLink.mockReset();
  retry.mockReset();
});

it("shows a copyable direct HR entry link", async () => {
  issueManualLink.mockResolvedValue({ path: "/api/v1/public/onboarding-materials/#manual-token", expires_at: "2026-11-24T00:00:00Z" });
  render(<AppProviders><OfferMaterialsPage canReview canIssue /></AppProviders>);
  fireEvent.click(await screen.findByText("打开入职资料填写页"));
  expect(issueManualLink).toHaveBeenCalledExactlyOnceWith();
  expect(await screen.findByText("填写链接已生成")).toBeInTheDocument();
  const open = await screen.findByRole("link", { name: "打开资料填写页" });
  expect(open).toHaveAttribute("href", expect.stringContaining("/api/v1/public/onboarding-materials/?return_to="));
  expect(screen.getByRole("button", { name: /复制填写链接/ })).toBeInTheDocument();
});

it.each([
  [2, "awaiting_candidate", "暂未找到同招聘编号的候选人"],
  [2, "awaiting_onboarding", "入职清单尚未生成"],
  [3, "missing_number", "请联系招聘核对并补齐来源编号"],
] as const)("shows the reason for submission %s (%s) in place", async (id, reason, expected) => {
  retry.mockResolvedValue(result(id, reason));
  open(); await screen.findByText("测试资料-2");
  fireEvent.click(button(id));
  const feedback = await screen.findByRole("status");
  await waitFor(() => expect(feedback).toHaveTextContent(expected));
  expect(feedback).toHaveTextContent("关联结果无变化");
  expect(feedback.closest("tr")?.previousElementSibling).toHaveTextContent("测试资料-" + id);
  expect(load).toHaveBeenCalledTimes(1);
});
it("shows concrete missing material fields in the submission list", async () => {
  open();
  expect(await screen.findByText("银行卡附件（正反面 PDF）")).toBeInTheDocument();
  expect(screen.getAllByText("—").length).toBeGreaterThan(0);
});
it("deduplicates clicks and a later row keeps its own reply", async () => {
  const slow = deferred();
  retry.mockReturnValueOnce(slow.promise).mockResolvedValueOnce(result(3, "missing_number"));
  open(); await screen.findByText("测试资料-2");
  const second = button(2);
  fireEvent.click(second); fireEvent.click(second);
  expect(screen.getByRole("button", { name: /核对中/ })).toBeInTheDocument();
  expect(retry).toHaveBeenCalledTimes(1);
  fireEvent.click(button(3));
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("来源缺少招聘编号"));
  await act(async () => slow.resolve(result(2, "awaiting_candidate")));
  expect(screen.getByRole("status")).toHaveTextContent("资料 #3");
});
it("keeps the receipt visible after the record leaves a searched, paged pending view", async () => {
  let matched = false;
  load.mockImplementation(async (status, search, offset) => ({
    count: matched ? 25 : 26, offer_sync_available: true, items: offset === 25 && status === "PENDING" && search === "R" ?
      (matched ? [] : [row(2)]) : [row(1)],
  }));
  retry.mockImplementation(async () => { matched = true; return result(2, "matched", true); });
  open(); await screen.findByText("测试资料-1");
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "关联状态" }));
  fireEvent.click((await screen.findAllByText("待关联")).find(el => el.classList.contains("ant-select-item-option-content"))!);
  const search = screen.getByPlaceholderText("姓名、招聘编号、员工编号或 Offer 来源");
  fireEvent.change(search, { target: { value: "R" } });
  fireEvent.keyDown(search, { key: "Enter", code: "Enter", keyCode: 13 });
  fireEvent.click(await screen.findByTitle("2"));
  await screen.findByText("测试资料-2"); fireEvent.click(button(2));
  await waitFor(() => expect(screen.queryByText("测试资料-2")).not.toBeInTheDocument());
  expect(screen.getByRole("status")).toHaveTextContent("资料 #2 · 关联已更新。资料已按招聘编号关联到入职清单");
  expect(load).toHaveBeenCalledWith("PENDING", "R", 25, expect.any(AbortSignal));
  await waitFor(() => expect(load).toHaveBeenLastCalledWith("PENDING", "R", 0, expect.any(AbortSignal)));
  expect(screen.getByRole("status")).toHaveTextContent("资料 #2 · 关联已更新");
});
it("keeps the confirmed row result if refreshing its list is temporarily unavailable", async () => {
  load.mockResolvedValueOnce({ count: 2, offer_sync_available: true, items: rows }).mockRejectedValueOnce(new Error("列表暂不可用"));
  retry.mockResolvedValue(result(2, "matched", true));
  open(); await screen.findByText("测试资料-2"); fireEvent.click(button(2));
  await waitFor(() => expect(screen.queryByText("测试资料-2")).not.toBeInTheDocument());
  expect(screen.getByRole("status")).toHaveTextContent("资料 #2 · 关联已更新");
});
it.each([403, 404])("forgets previous feedback after list access is denied (%i)", async status => {
  load.mockResolvedValueOnce({ count: 2, offer_sync_available: true, items: rows })
    .mockRejectedValueOnce(new ApiError(status, "资料不可访问"))
    .mockRejectedValueOnce(new Error("列表暂不可用"));
  retry.mockResolvedValue(result(2, "matched", true));
  open(); await screen.findByText("测试资料-2"); fireEvent.click(button(2));
  await screen.findByText("当前无权访问或记录不存在，已清除页面资料。");
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /重\s*试/ }));
  await screen.findByText("列表暂不可用");
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
  expect(retry).toHaveBeenCalledTimes(1);
});
it("lets a failed request be retried and clears in-flight results on a permission change", async () => {
  const slow = deferred();
  retry.mockRejectedValueOnce(new Error("network")).mockReturnValueOnce(slow.promise);
  open(); await screen.findByText("测试资料-2"); fireEvent.click(button(2));
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("未能确认结果"));
  fireEvent.click(button(2));
  load.mockRejectedValueOnce(new ApiError(403, "权限已变更"));
  act(() => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  await act(async () => { slow.resolve(result(2, "awaiting_candidate")); });
  await waitFor(() => expect(screen.queryByText("测试资料-2")).not.toBeInTheDocument());
  expect(screen.queryByText(/未能确认结果|暂未找到同招聘编号/)).not.toBeInTheDocument();
});

it("formats manual offer source keys in Chinese without raw prefix", async () => {
  load.mockResolvedValue({
    count: 1,
    offer_sync_available: true,
    items: [{ ...row(1), source_key: "manual:1427" }],
  });
  open();
  expect(await screen.findByText("手动登记 #1427")).toBeInTheDocument();
  expect(screen.queryByText("manual:1427")).not.toBeInTheDocument();
});

it("disables offer sync with explanation when backend reports offer source unconfigured and wraps long links", async () => {
  load.mockResolvedValue({ count: 1, offer_sync_available: false, items: [row(1)] });
  issueManualLink.mockResolvedValue({
    path: "/api/v1/public/onboarding-materials/#" + "a".repeat(120),
    expires_at: null,
  });
  render(<AppProviders><OfferMaterialsPage canReview canIssue /></AppProviders>);
  const syncBtn = await screen.findByRole("button", { name: "同步飞书 Offer" });
  expect(syncBtn).toBeDisabled();
  expect(screen.getByText("当前环境未配置飞书 Offer 源表")).toBeInTheDocument();

  fireEvent.click(screen.getByText("打开入职资料填写页"));
  const linkText = await screen.findByText(new RegExp("/api/v1/public/onboarding-materials/"));
  expect(linkText).toHaveStyle({ wordBreak: "break-all" });
  expect(screen.getByText(/不会使已发放的未提交链接失效/)).toBeInTheDocument();
});

it("clips multi-item missing fields cell within its column without overflowing into match status", async () => {
  load.mockResolvedValue({
    count: 1,
    offer_sync_available: true,
    items: [{
      ...row(64, true),
      material_check: {
        state: "INCOMPLETE",
        missing_fields: ["证件附件", "学历证明附件", "当前联系电话", "银行卡附件"],
      },
    }],
  });
  open();
  const badge = await screen.findByText("缺 4 项");
  const container = badge.parentElement!;
  expect(container).toHaveStyle({ overflow: "hidden", width: "100%" });
  expect(within(container).getByText("证件附件、学历证明附件 等")).toBeInTheDocument();
  expect(container.closest("td")).toHaveStyle({ overflow: "hidden" });
});

it("persists review search, status, page and active tab per account", async () => {
  load.mockResolvedValue({ count: 30, offer_sync_available: true, items: rows });
  const first = render(
    <AppProviders>
      <PilotNavigationProvider path="/hr/onboarding-materials" userId={1}>
        <OfferMaterialsPage canReview canIssue />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText("测试资料-2");
  const search = screen.getByPlaceholderText("姓名、招聘编号、员工编号或 Offer 来源");
  fireEvent.change(search, { target: { value: "R-2" } });
  fireEvent.keyDown(search, { key: "Enter", code: "Enter", keyCode: 13 });
  fireEvent.click(await screen.findByTitle("2"));
  await waitFor(() => expect(load).toHaveBeenLastCalledWith("all", "R-2", 25, expect.any(AbortSignal)));
  first.unmount();

  const restored = render(
    <AppProviders>
      <PilotNavigationProvider path="/hr/onboarding-materials" userId={1}>
        <OfferMaterialsPage canReview canIssue />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText("测试资料-2");
  expect(screen.getByPlaceholderText("姓名、招聘编号、员工编号或 Offer 来源")).toHaveValue("R-2");
  expect(screen.getByTitle("2")).toHaveClass("ant-pagination-item-active");
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  await waitFor(() => expect(load).toHaveBeenLastCalledWith("all", "", 0, expect.any(AbortSignal)));
  restored.unmount();
});
