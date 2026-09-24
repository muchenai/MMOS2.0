import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { RequirementsList } from "./RequirementsPage";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get },
}));

const rows = [
  {
    id: 1,
    name: "待补充需求",
    customer_id: 1,
    business_type: "语音",
    confidentiality_level: "内部",
    status: "INCOMPLETE",
    version: 1,
  },
  {
    id: 2,
    name: "可承接需求",
    customer_id: 2,
    business_type: "文本",
    confidentiality_level: "内部",
    status: "AVAILABLE",
    version: 1,
  },
];

beforeEach(() => {
  vi.resetAllMocks();
  get.mockResolvedValue({
    data: { count: rows.length, items: rows },
    response: new Response(),
  });
});

it("shows requirement statuses in one list and requests the selected status", async () => {
  get.mockImplementation((_path, config) => {
    const selectedStatus = config?.params?.query?.status;
    const items = selectedStatus === "AVAILABLE" ? [rows[1]] : rows;
    return Promise.resolve({
      data: { count: items.length, items },
      response: new Response(),
    });
  });
  render(<RequirementsList navigate={vi.fn()} />);

  expect(await screen.findByText("待补充需求")).toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: /可承接/ })).not.toBeInTheDocument();

  fireEvent.mouseDown(screen.getByRole("combobox", { name: "需求状态" }));
  fireEvent.click(screen.getByText("可承接", { selector: ".ant-select-item-option-content" }));

  await waitFor(() => {
    expect(get).toHaveBeenLastCalledWith(
      "/api/v1/annotation-projects/requirements",
      expect.objectContaining({
        params: { query: { search: "", offset: 0, limit: 20, status: "AVAILABLE" } },
      }),
    );
    expect(screen.getByText("可承接需求")).toBeInTheDocument();
    expect(screen.queryByText("待补充需求")).not.toBeInTheDocument();
  });
});

it("does not render removed business fields in the requirement pool", async () => {
  render(<RequirementsList navigate={vi.fn()} />);
  await screen.findByText("待补充需求");

  expect(screen.queryByText("白名单")).not.toBeInTheDocument();
  expect(screen.queryByText("项目招募不使用")).not.toBeInTheDocument();
});
