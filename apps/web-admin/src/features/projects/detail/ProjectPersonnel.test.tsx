import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ProjectPersonnel } from "./ProjectPersonnel";

const { personnel } = vi.hoisted(() => ({ personnel: vi.fn() }));
vi.mock("../api", async importOriginal => ({
  ...await importOriginal<typeof import("../api")>(),
  api: { projectPersonnel: personnel },
}));

const rows = [
    { key: "person:1", employee_no: "E001", name: "参与人员", position: "质检组长", member_type: "INTERNAL", external_subject_id: null, identity_status: null, roles: ["QA"], current_member: true, sources: ["职责配置", "产出同步"], work_types: ["试标", "质检"], first_work_date: "2026-10-01", last_work_date: "2026-10-12" },
    { key: "person:2", employee_no: "E002", name: "历史参与人员", position: "", member_type: "INTERNAL", external_subject_id: null, identity_status: null, roles: [], current_member: false, sources: ["产出同步"], work_types: ["标注"], first_work_date: "2026-10-02", last_work_date: "2026-10-09" },
];
beforeEach(() => personnel.mockResolvedValue(rows));

it("separates configuration and output participation, retaining a person in both when applicable", async () => {
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  const configured = within(await screen.findByRole("group", { name: "项目管理人员" }));
  const output = within(screen.getByRole("group", { name: "在项人员" }));
  expect(configured.getByText("参与人员")).toBeVisible();
  expect(configured.queryByText("历史参与人员")).not.toBeInTheDocument();
  expect(configured.getByText("职责配置")).toBeVisible();
  expect(configured.queryByText("产出同步")).not.toBeInTheDocument();
  expect(output.getByText("参与人员")).toBeVisible();
  expect(screen.queryByRole("dialog", { name: "历史参与人员" })).not.toBeInTheDocument();
  fireEvent.click(output.getByRole("button", { name: /查看历史参与人员/ }));
  const history = within(await screen.findByRole("dialog"));
  expect(history.getByText("历史参与人员（1）")).toBeInTheDocument();
  expect(history.getByText("历史参与人员")).toBeInTheDocument();
  expect(output.getByText("2026-10-01")).toBeVisible();
  expect(output.getByText("2026-10-12")).toBeVisible();
  expect(output.getByText("试标、质检")).toBeVisible();
  expect(screen.queryByText("标注员")).not.toBeInTheDocument();
});

it("places the current roster above configuration and opens history on demand", async () => {
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  const configured = await screen.findByRole("group", { name: "项目管理人员" });
  const current = screen.getByRole("group", { name: "在项人员" });
  expect(configured).toHaveClass("project-personnel-config");
  expect(current).toHaveClass("project-personnel-current");
  expect(current.nextElementSibling).toBe(configured);
  expect(screen.getByRole("button", { name: /查看历史参与人员/ })).toHaveTextContent("1");
  expect(screen.queryByRole("group", { name: "历史参与人员" })).not.toBeInTheDocument();
});

it("paginates each section independently with ten people per page", async () => {
  personnel.mockResolvedValue([
    ...Array.from({ length: 12 }, (_, index) => ({ ...rows[0], key: `c${index}`, name: `配置成员${index}`, current_member: false, sources: ["职责配置"] })),
    ...Array.from({ length: 12 }, (_, index) => ({ ...rows[1], key: `o${index}`, name: `同步成员${index}`, current_member: true })),
  ]);
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  const configured = within(await screen.findByRole("group", { name: "项目管理人员" }));
  const output = within(screen.getByRole("group", { name: "在项人员" }));
  expect(configured.getByText("配置成员0")).toBeVisible();
  expect(configured.queryByText("配置成员10")).not.toBeInTheDocument();
  expect(output.getByText("同步成员0")).toBeVisible();
  expect(output.queryByText("同步成员10")).not.toBeInTheDocument();
  fireEvent.click(output.getByTitle("2"));
  expect(output.getByText("同步成员10")).toBeVisible();
  expect(configured.getByText("配置成员0")).toBeVisible();
  fireEvent.click(configured.getByTitle("2"));
  expect(configured.getByText("配置成员10")).toBeVisible();
  expect(output.getByText("同步成员10")).toBeVisible();
});

it("shows separate empty states", async () => {
  personnel.mockResolvedValue([]);
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  expect(await screen.findByText("暂无项目管理人员")).toBeVisible();
  expect(screen.getByText("暂无在项人员")).toBeVisible();
});

it("shows external identifiers without inventing company positions and filters output without losing configured people", async () => {
  personnel.mockResolvedValue([...rows, { ...rows[1], key: "external:3", employee_no: "EXT0003", name: "外部张三", member_type: "EXTERNAL", external_subject_id: 3, current_member: true, identity_status: "UNVERIFIED" }]);
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  const configured = within(await screen.findByRole("group", { name: "项目管理人员" }));
  const output = within(screen.getByRole("group", { name: "在项人员" }));
  expect(output.getByRole("columnheader", { name: "姓名 / 人员编号" })).toBeVisible();
  expect(output.getByText("EXT0003")).toBeVisible();
  expect(output.getByText("未核实")).toBeVisible();
  const externalRow = output.getByText("外部张三").closest("tr")!;
  expect(within(externalRow).getAllByText("—").length).toBeGreaterThan(0);
  fireEvent.change(output.getByRole("textbox", { name: "搜索项目成员" }), { target: { value: "EXT0003" } });
  expect(output.getByText("外部张三")).toBeVisible();
  expect(output.queryByText("历史参与人员")).not.toBeInTheDocument();
  expect(configured.getByText("参与人员")).toBeVisible();
});

it("shows pending relation review separately from historical participation", async () => {
  personnel.mockResolvedValue([
    { ...rows[0], relation_review_state: "PENDING_REVIEW" },
    { ...rows[1], relation_review_state: "HISTORICAL" },
  ]);
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  const output = within(await screen.findByRole("group", { name: "在项人员" }));
  expect(output.getByText("待核对")).toBeVisible();
  fireEvent.click(output.getByRole("button", { name: /查看历史参与人员/ }));
  const history = within(await screen.findByRole("dialog"));
  expect(history.getByText("历史关系")).toBeInTheDocument();
});

it("filters external participation independently of configured internal staff", async () => {
  personnel.mockResolvedValue([...rows, { ...rows[1], key: "external:3", employee_no: "EXT0003", name: "外部张三", member_type: "EXTERNAL", external_subject_id: 3, current_member: true, identity_status: "UNVERIFIED" }]);
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  const configured = within(await screen.findByRole("group", { name: "项目管理人员" }));
  const output = within(screen.getByRole("group", { name: "在项人员" }));
  fireEvent.mouseDown(output.getByRole("combobox", { name: "人员性质" }));
  fireEvent.click(await screen.findByText("外部人员", { selector: ".ant-select-item-option-content" }));
  expect(output.getByText("EXT0003")).toBeVisible();
  expect(output.queryByText("E001")).not.toBeInTheDocument();
  expect(configured.getByText("E001")).toBeVisible();
});
