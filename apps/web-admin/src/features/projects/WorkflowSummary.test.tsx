import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ApplicationList } from "./ApplicationList";
import { TrialsList } from "./TrialsPage";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
const ok = (data: unknown) => ({ data, response: new Response() });

beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("applications/summary")) return ok({ visible: 32, pending: 12, my_drafts: 3, my_returned: 2 });
    if (path.endsWith("trials/summary")) return ok({ in_progress: 24, retrospective: 3, succeeded: 16, failed: 2 });
    return ok({ count: 0, items: [], can_claim: true });
  });
});

it("shows full application totals independently of empty filtered lists and selected tabs", async () => {
  render(<ApplicationList navigate={vi.fn()} />);
  await waitFor(() => expect(screen.getByLabelText("待审核数量")).toHaveTextContent("12"));
  expect(screen.queryByLabelText("可见申请数量")).not.toBeInTheDocument();
  expect(screen.getByLabelText("待审核数量")).toHaveTextContent("12");
  expect(screen.getByLabelText("我的草稿数量")).toHaveTextContent("3");
  expect(screen.getByLabelText("需重新提交数量")).toHaveTextContent("2");
  fireEvent.click(screen.getByRole("tab", { name: "待审核" }));
  fireEvent.change(screen.getByPlaceholderText("搜索项目名称、客户、PM 或项目编号"), { target: { value: "无匹配" } });
  fireEvent.keyDown(screen.getByPlaceholderText("搜索项目名称、客户、PM 或项目编号"), { key: "Enter", code: "Enter" });
  expect(screen.getByLabelText("待审核数量")).toHaveTextContent("12");
});

it("shows trial status totals from the server rather than the current page", async () => {
  render(<TrialsList navigate={vi.fn()} />);
  await waitFor(() => expect(screen.getByLabelText("试标中数量")).toHaveTextContent("24"));
  expect(screen.getByLabelText("复盘中数量")).toHaveTextContent("3");
  expect(screen.getByLabelText("试标成功数量")).toHaveTextContent("16");
  expect(screen.getByLabelText("试标失败数量")).toHaveTextContent("2");
});

it("does not present loading or failed statistics as zero and leaves the list usable", async () => {
  let reject!: (error: Error) => void;
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/summary")) return new Promise((_, fail) => { reject = fail; });
    return ok({ count: 0, items: [], can_claim: true });
  });
  render(<ApplicationList navigate={vi.fn()} />);
  expect(screen.getByLabelText("待审核数量")).toHaveTextContent("—");
  reject(new Error("network unavailable"));
  expect(await screen.findByRole("alert")).toHaveTextContent("统计暂时无法加载");
  expect(screen.getByLabelText("待审核数量")).toHaveTextContent("—");
  expect(screen.getByRole("tab", { name: "待审核" })).toBeInTheDocument();
});
