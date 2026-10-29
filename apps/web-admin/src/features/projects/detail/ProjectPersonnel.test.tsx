import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ProjectPersonnel } from "./ProjectPersonnel";

vi.mock("../api", async importOriginal => ({
  ...await importOriginal<typeof import("../api")>(),
  api: { projectPersonnel: vi.fn().mockResolvedValue([
    { key: "person:1", employee_no: "E001", name: "参与人员", position: "质检组长", roles: ["QA"], sources: ["职责配置", "产出同步"], work_types: ["试标", "质检"], first_work_date: "2026-10-01", last_work_date: "2026-10-12" },
    { key: "person:2", employee_no: "E002", name: "历史参与人员", position: "", roles: [], sources: ["产出同步"], work_types: ["标注"], first_work_date: "2026-10-02", last_work_date: "2026-10-09" },
  ]) },
}));

it("shows output provenance and date ranges separately from configured project roles", async () => {
  render(<ProjectPersonnel projectId={1} onDenied={vi.fn()} />);
  expect(await screen.findByText("参与人员")).toBeVisible();
  expect(screen.getByRole("columnheader", { name: "来源" })).toBeVisible();
  expect(screen.getByRole("columnheader", { name: "项目角色" })).toBeVisible();
  expect(screen.getAllByText("产出同步")).toHaveLength(2);
  expect(screen.getByText("2026-10-01")).toBeVisible();
  expect(screen.getByText("2026-10-12")).toBeVisible();
  expect(screen.getByText("试标、质检")).toBeVisible();
  expect(screen.queryByText("标注员")).not.toBeInTheDocument();
});
