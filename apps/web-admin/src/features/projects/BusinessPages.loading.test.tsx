import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { legacyCapabilities } from "../../test/fixtures";

vi.mock("./ProjectDetail", () => {
  throw new Error("Requirement navigation must not import the project detail page");
});
vi.mock("../../shared/api/client", () => ({
  erpApi: {
    GET: vi.fn(async () => ({ data: { count: 0, items: [] }, response: new Response() })),
  },
}));

it("opens the requirement list without loading project detail code", async () => {
  const { default: BusinessPages } = await import("./BusinessPages");
  render(<BusinessPages path="/requirements" navigate={vi.fn()} userId={1} capabilities={{
    ...legacyCapabilities,
    can_view_projects: true,
    can_edit_projects: false,
    can_direct_create_project: false,
    manage_all_projects: false,
    manage_customers: false,
    manage_people: false,
    manage_person_links: false,
    person_id: 1,
  }} />);
  expect(screen.getByRole("status", { name: "正在加载需求列表" })).toBeInTheDocument();
  // Keep the cold dynamic import in this isolation test; allow it to finish
  // before asserting the server's empty result (RTL defaults to just 1 second).
  expect(await screen.findByText("暂无需求", {}, { timeout: 10_000 })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "需求列表" })).not.toBeInTheDocument();
});
