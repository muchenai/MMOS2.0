import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import dayjs from "dayjs";
import { beforeEach, expect, it, vi } from "vitest";
import { hrApi } from "./api";
import { CandidateListPage } from "./CandidateListPage";

vi.mock("./api", () => ({
  hrApi: { localTrainingCandidates: vi.fn().mockResolvedValue([]), candidateSampleConfirmations: vi.fn(), confirmCandidateSamples: vi.fn(), supplementCandidateCopy: vi.fn() },
}));

vi.mock("antd", async importOriginal => {
  const original = await importOriginal<typeof import("antd")>();
  return {
    ...original,
    DatePicker: {
      ...original.DatePicker,
      RangePicker: ({ onChange }: { onChange: (range: [dayjs.Dayjs, dayjs.Dayjs]) => void }) =>
        <button type="button" onClick={() => onChange([dayjs("2026-11-12"), dayjs("2026-11-13")])}>
          选择测试日期
        </button>,
    },
  };
});

beforeEach(() => {
  vi.mocked(hrApi.candidateSampleConfirmations).mockResolvedValue({ confirmed_ids: [] });
});

it("paginates local candidates and previews same-name supplement results", async () => {
  render(<CandidateListPage />);
  expect(screen.getByText("本地测试数据")).toBeInTheDocument();
  expect(screen.getByTitle("4")).toBeInTheDocument();

  await waitFor(() => expect(screen.getByRole("button", { name: "补录候选人" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "补录候选人" }));
  const dialog = within(await screen.findByRole("dialog"));
  fireEvent.click(dialog.getByRole("button", { name: /^查\s*询$/ }));
  expect(await dialog.findByText("请至少填写姓名或选择到岗日期区间。")).toBeInTheDocument();

  fireEvent.change(dialog.getByPlaceholderText("请输入完整姓名"), { target: { value: "林小满" } });
  fireEvent.click(dialog.getByRole("button", { name: /^查\s*询$/ }));
  expect(await dialog.findByText("招聘编号缺失")).toBeInTheDocument();
  expect(dialog.getByText("兼职分流")).toBeInTheDocument();
  expect(dialog.getByText("岗位待核对")).toBeInTheDocument();
  expect(dialog.getAllByText("林小满")).toHaveLength(4);
});

it("keeps confirmed samples after reopening the page and blocks duplicate confirmation", async () => {
  vi.mocked(hrApi.confirmCandidateSamples).mockResolvedValue({ confirmed_ids: ["sample-1"] });
  const page = render(<CandidateListPage />);
  await waitFor(() => expect(screen.getByRole("button", { name: "补录候选人" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "补录候选人" }));
  const dialog = within(await screen.findByRole("dialog"));
  fireEvent.change(dialog.getByPlaceholderText("请输入完整姓名"), { target: { value: "林小满" } });
  fireEvent.click(dialog.getByRole("button", { name: /^查\s*询$/ }));

  const missingNumber = await dialog.findByText("招聘编号缺失");
  const row = within(missingNumber.closest("tr")!);
  fireEvent.click(row.getByRole("checkbox"));
  fireEvent.click(dialog.getByRole("button", { name: /确认补录/ }));
  expect(await row.findByText("已补录")).toBeInTheDocument();
  expect(row.getByRole("checkbox")).toBeDisabled();
  expect(dialog.getByRole("button", { name: /确认补录/ })).toBeDisabled();

  expect(hrApi.confirmCandidateSamples).toHaveBeenCalledWith(["sample-1"]);
  vi.mocked(hrApi.candidateSampleConfirmations).mockResolvedValue({ confirmed_ids: ["sample-1"] });
  page.unmount();
  render(<CandidateListPage />);
  expect(await screen.findAllByText("已补录")).toHaveLength(1);
});

it("previews a de-identified file and confirms the same batch", async () => {
  const records = [{ record_id: "rec-demo", fields: { fldhDTv78Z: "DEMO-1" } }];
  const row = {
    source_record_id: "rec-demo", outcome: "internal", recruitment_link: "incomplete", created: false,
  } as const;
  vi.mocked(hrApi.supplementCandidateCopy)
    .mockResolvedValueOnce([row])
    .mockResolvedValueOnce([{ ...row, created: true }]);

  render(<CandidateListPage />);
  fireEvent.click(screen.getByRole("button", { name: "从文件导入" }));
  const dialog = within(await screen.findByRole("dialog"));
  const file = new File([JSON.stringify(records)], "sample.json", { type: "application/json" });
  Object.defineProperty(file, "text", { value: async () => JSON.stringify(records) });
  fireEvent.change(dialog.getByLabelText("选择候选人文件（JSON）"), { target: { files: [file] } });
  await waitFor(() => expect(dialog.getByLabelText("文件内容（也可直接粘贴 JSON）")).toHaveValue(JSON.stringify(records)));
  fireEvent.click(dialog.getByRole("button", { name: "选择测试日期" }));
  fireEvent.click(dialog.getByRole("button", { name: /预\s*览/ }));
  expect(await dialog.findByText("可导入")).toBeInTheDocument();
  const payload = { records, arrival_from: "2026-11-12", arrival_through: "2026-11-13" };
  expect(hrApi.supplementCandidateCopy).toHaveBeenNthCalledWith(1, { ...payload, apply: false });

  fireEvent.click(dialog.getByRole("button", { name: /确认导入/ }));
  expect(await dialog.findByText("已入库")).toBeInTheDocument();
  expect(hrApi.supplementCandidateCopy).toHaveBeenNthCalledWith(2, { ...payload, apply: true });
  expect(dialog.getByRole("button", { name: /确认导入/ })).toBeDisabled();
});
