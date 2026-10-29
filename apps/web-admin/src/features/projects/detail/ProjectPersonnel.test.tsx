import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ProjectPersonnel } from "./ProjectPersonnel";

const { personnel } = vi.hoisted(() => ({ personnel: vi.fn() }));
vi.mock("../api", async importOriginal => ({
  ...await importOriginal<typeof import("../api")>(),
  api: { projectPersonnel: personnel },
}));

const rows = [
    { key: "person:1", employee_no: "E001", name: "参与人员", position: "质检组长", roles: ["QA"], sources: ["职责配置", "产出同步"], work_types: ["试标", "质检"], first_work_date: "2026-10-01", last_work_date: "2026-10-12" },
    { key: "person:2", employee_no: "E002", name: "历史参与人员", position: "", roles: [], sources: ["产出同步"], work_types: ["标注"], first_work_date: "2026-10-02", last_work_date: "2026-10-09" },
];
beforeEach(() => personnel.mockResolvedValue(rows));

it("separates configuration and output participation, retaining a person in both when applicable", async () => {
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  const configured = within(await screen.findByRole("group", { name: "配置人员" }));
  const output = within(screen.getByRole("group", { name: "项目成员" }));
  expect(configured.getByText("参与人员")).toBeVisible();
  expect(configured.queryByText("历史参与人员")).not.toBeInTheDocument();
  expect(configured.getByText("职责配置")).toBeVisible();
  expect(configured.queryByText("产出同步")).not.toBeInTheDocument();
  expect(output.getByText("参与人员")).toBeVisible();
  expect(output.getByText("历史参与人员")).toBeVisible();
  expect(output.getByText("2026-10-01")).toBeVisible();
  expect(output.getByText("2026-10-12")).toBeVisible();
  expect(output.getByText("试标、质检")).toBeVisible();
  expect(screen.queryByText("标注员")).not.toBeInTheDocument();
});

it("paginates each section independently with ten people per page", async () => {
  personnel.mockResolvedValue([
    ...Array.from({ length: 12 }, (_, index) => ({ ...rows[0], key: `c${index}`, name: `配置成员${index}`, sources: ["项目成员"] })),
    ...Array.from({ length: 12 }, (_, index) => ({ ...rows[1], key: `o${index}`, name: `同步成员${index}` })),
  ]);
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  const configured = within(await screen.findByRole("group", { name: "配置人员" }));
  const output = within(screen.getByRole("group", { name: "项目成员" }));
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
  expect(await screen.findByText("暂无配置人员")).toBeVisible();
  expect(screen.getByText("暂无项目成员")).toBeVisible();
});
