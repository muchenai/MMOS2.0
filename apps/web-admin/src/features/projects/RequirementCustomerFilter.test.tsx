import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { RequirementsList } from "./RequirementsList";
import { RequirementDetail } from "./RequirementsPage";
import { requirementFixture } from "../../test/fixtures";
import { requirementReturnTo } from "./requirementFilters";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
beforeEach(() => {
  window.history.replaceState({}, "", "/requirements");
  get.mockReset();
  get.mockImplementation((url: string) => Promise.resolve({ response: new Response(), data:
    url.endsWith("/customer-options") ? { count: 1, items: [{ id: 42, label: "客户甲 · KH42" }] }
      : url.endsWith("/{requirement_id}") ? requirementFixture : { count: 0, items: [] },
  }));
});
afterEach(() => window.history.replaceState({}, "", "/"));

it("restores customer, search, page and status from URL and carries filters between tabs", async () => {
  window.history.replaceState({}, "", "/requirements?customer_id=42&search=语音&page=3&status=AVAILABLE");
  const navigate = vi.fn();
  render(<RequirementsList navigate={navigate} />);
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/requirements", expect.objectContaining({
    params: { query: { customer_id: 42, search: "语音", offset: 40, limit: 20, status: "AVAILABLE" } },
  })));
  expect(await screen.findByText("客户甲 · KH42")).toBeInTheDocument();
  expect(screen.getByLabelText("搜索需求")).toHaveValue("语音");
  fireEvent.click(screen.getByRole("tab", { name: "已承接" }));
  const target = new URL(navigate.mock.calls[0][0], window.location.origin);
  expect(target.pathname).toBe("/requirements/claimed");
  expect(target.searchParams.get("customer_id")).toBe("42");
  expect(target.searchParams.get("search")).toBe("语音");
  expect(target.searchParams.has("page")).toBe(false);
  expect(target.searchParams.has("status")).toBe(false);
});

it("selects and clears customer while preserving search and resetting pagination", async () => {
  window.history.replaceState({}, "", "/requirements?search=语音&page=3");
  render(<RequirementsList navigate={vi.fn()} />);
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "客户" }));
  fireEvent.click(await screen.findByText("客户甲 · KH42"));
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/requirements", expect.objectContaining({
    params: { query: expect.objectContaining({ customer_id: 42, search: "语音", offset: 0 }) },
  })));
  expect(new URLSearchParams(window.location.search).get("customer_id")).toBe("42");
  fireEvent.click(screen.getByLabelText("清空客户"));
  await waitFor(() => expect(new URLSearchParams(window.location.search).has("customer_id")).toBe(false));
  expect(new URLSearchParams(window.location.search).get("search")).toBe("语音");
});

it("returns from detail to the filtered list", async () => {
  window.history.replaceState({}, "", "/requirements/1?return_to=" + encodeURIComponent("/requirements/claimed?customer_id=42&page=2"));
  const navigate = vi.fn();
  render(<RequirementDetail id={1} navigate={navigate} canClaim={false} />);
  fireEvent.click(await screen.findByRole("button", { name: "返回需求列表" }));
  expect(navigate).toHaveBeenCalledWith("/requirements/claimed?customer_id=42&page=2");
});

it.each(["https://example.com/requirements", "//example.com/requirements", "/projects", "/requirements/1"])("rejects unsafe or non-list return path %s", target => {
  window.history.replaceState({}, "", "/requirements/1?return_to=" + encodeURIComponent(target));
  expect(requirementReturnTo()).toBe("/requirements");
});

it("shows customer loading failure and retries without treating it as an empty list", async () => {
  get.mockImplementation((url: string) => url.endsWith("/customer-options")
    ? Promise.reject(new Error("network error"))
    : Promise.resolve({ response: new Response(), data: { count: 0, items: [] } }));
  render(<RequirementsList navigate={vi.fn()} />);
  expect(await screen.findByRole("alert")).toHaveTextContent("加载失败");
  get.mockResolvedValue({ response: new Response(), data: { count: 1, items: [{ id: 42, label: "客户甲 · KH42" }] } });
  fireEvent.click(screen.getByRole("button", { name: /重\s*试/ }));
  await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "客户" }));
  expect(await screen.findByText("客户甲 · KH42")).toBeInTheDocument();
});

it("pages and searches customer choices beyond the first page", async () => {
  get.mockImplementation((url: string, options: { params: { query: { offset: number; search: string } } }) => {
    const query = options.params.query;
    return Promise.resolve({ response: new Response(), data: url.endsWith("/customer-options")
      ? { count: 21, items: [{ id: query.offset ? 21 : 1, label: query.offset ? "末页客户 · KH21" : "首页客户 · KH1" }] }
      : { count: 0, items: [] } });
  });
  render(<RequirementsList navigate={vi.fn()} />);
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "客户" }));
  fireEvent.click(await screen.findByRole("button", { name: "下一页" }));
  expect(await screen.findByText("末页客户 · KH21")).toBeInTheDocument();
  fireEvent.change(screen.getByRole("combobox", { name: "客户" }), { target: { value: "KH21" } });
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/requirements/customer-options", expect.objectContaining({
    params: { query: { search: "KH21", offset: 0, limit: 20 } },
  })));
});
