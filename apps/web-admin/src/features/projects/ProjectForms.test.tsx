import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ProjectCreate } from "./ProjectForms";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get, POST: post },
}));

beforeEach(() => {
  vi.resetAllMocks();
  get.mockResolvedValue({
    data: { count: 0, items: [] },
    response: new Response(),
  });
});

it("requires a parent and labels the compatibility action as child creation", async () => {
  render(<ProjectCreate onCreated={vi.fn()} />);

  expect(
    screen.getByText(/根项目必须从需求承接和审核流程创建/),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "创建子项目" }));

  expect(await screen.findByText("请选择父项目")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
