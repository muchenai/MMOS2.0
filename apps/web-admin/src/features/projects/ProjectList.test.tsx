import { render, screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ProjectList } from "./ProjectList";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

beforeEach(() => { get.mockReset(); });

it("shows the requested project master columns, current phase and sticky identifiers", async () => {
  get.mockResolvedValue({
    data: {
      count: 2,
      items: [
        {
          project_id: 1,
          project_code: "PRJ-001",
          project_name: "语音项目",
          customer_name: "客户甲",
          pm_name: "张三",
          business_type: "标注",
          status: "TRIAL",
          confidentiality_level: "内部",
          risk_level: "高",
          started_on: "2026-09-01",
          ended_on: null,
        },
        {
          project_id: 2,
          project_code: "PRJ-002",
          project_name: "文本项目",
          customer_name: "客户乙",
          pm_name: "李四",
          business_type: "审核",
          status: "QUOTING",
          confidentiality_level: "公开",
          risk_level: null,
          started_on: null,
          ended_on: null,
        },
      ],
    },
    response: new Response(),
  });

  render(<ProjectList manageAll navigate={vi.fn()} />);
  await screen.findByText("语音项目");

  expect(screen.getAllByRole("columnheader").map((header) => header.textContent)).toEqual([
    "项目编号", "项目名称", "客户", "PM", "任务类型", "项目状态", "密级",
    "风险等级", "起始日期", "结束日期", "项目阶段",
  ]);
  expect(screen.getByRole("columnheader", { name: "项目编号" })).toHaveClass("ant-table-cell-fix-start");
  expect(screen.getByRole("columnheader", { name: "项目名称" })).toHaveClass("ant-table-cell-fix-start");

  const trialRow = screen.getByRole("row", { name: /PRJ-001/ });
  expect(within(trialRow).getByText("高")).toBeInTheDocument();
  expect(within(trialRow).getByText("试标阶段")).toBeInTheDocument();
  expect(within(trialRow).getByText("2026-09-01")).toBeInTheDocument();
  const quotingRow = screen.getByRole("row", { name: /PRJ-002/ });
  expect(within(quotingRow).getByText("报价阶段")).toBeInTheDocument();
  expect(within(quotingRow).getAllByText("—").length).toBeGreaterThan(0);
});

it("keeps the separate quotation list focused on its existing columns", async () => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  render(<ProjectList manageAll={false} navigate={vi.fn()} quoting />);
  await screen.findByText("暂无项目");

  expect(screen.getAllByRole("columnheader").map((header) => header.textContent)).toEqual([
    "项目编号", "项目名称", "客户", "PM", "业务类型", "密级标记", "状态",
  ]);
});
