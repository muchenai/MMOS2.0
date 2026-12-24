import { render, screen, fireEvent } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ProjectSelect } from "./ProjectSelect";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
beforeEach(() => {
  get.mockReset();
  get.mockImplementation((path: string) => Promise.resolve({ response: new Response(), data:
    path.endsWith("/project-options")
      ? { count: 1, items: [{ id: 2, label: "可验收项目" }] }
      : { count: 1, items: [{ project_id: 1, project_code: "C0001202609280001", project_name: "已结束项目" }] },
  }));
});

it("offers only creation candidates when starting acceptance", async () => {
  render(<ProjectSelect purpose="acceptance" />);
  fireEvent.mouseDown(screen.getByRole("combobox"));
  expect(await screen.findByText("可验收项目")).toBeInTheDocument();
  expect(screen.queryByText(/已结束项目/)).not.toBeInTheDocument();
  // PRJ-20: no stray external prev/next pagination buttons for single-page acceptance selector.
  expect(screen.queryByRole("button", { name: "上一页" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "下一页" })).not.toBeInTheDocument();
});

it("retains ended projects in the historical filter", async () => {
  render(<ProjectSelect />);
  fireEvent.mouseDown(screen.getByRole("combobox"));
  expect(await screen.findByText("C0001202609280001 · 已结束项目")).toBeInTheDocument();
});
