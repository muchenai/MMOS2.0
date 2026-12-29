import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { RequirementsList } from "./RequirementsList";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

it("shows the customer name above its business code, never the database ID", async () => {
  get.mockResolvedValue({ response: new Response(), data: { count: 1, items: [{
    id: 12, requirement_code: "REQ-12", name: "展示需求", customer_id: 987654,
    customer_name: "真实客户", customer_code: "KH000002", business_type: "标注",
    confidentiality_level: "", status: "DRAFT", version: 1,
  }] } });
  const navigate = vi.fn();
  render(<RequirementsList navigate={navigate} />);
  const name = await screen.findByText("真实客户");
  const cell = name.closest("td")!;
  expect(within(cell).getByText("KH000002")).toBeInTheDocument();
  expect(cell.textContent).toBe("真实客户KH000002");
  expect(screen.queryByText("987654")).not.toBeInTheDocument();
  expect(screen.getByRole("columnheader", { name: "客户" })).toBeInTheDocument();
  fireEvent.click(name);
  expect(navigate).toHaveBeenCalledExactlyOnceWith("/requirements/12");
});

it("widens the customer column and renders long customer names with single-line ellipsis and hover tooltip (UI-C03)", async () => {
  const { readFileSync } = await import("node:fs");
  const { resolve } = await import("node:path");
  const css = readFileSync(resolve(import.meta.dirname, "../../../../../packages/ui/src/pages/commercial.css"), "utf8");
  expect(css).toMatch(/\.requirement-customer-name\s*\{[^}]*text-overflow:\s*ellipsis[^}]*white-space:\s*nowrap/);

  const longCustomer = "MMOS1021测试-非签单确认";
  get.mockResolvedValue({
    response: new Response(),
    data: {
      count: 1,
      items: [{
        id: 13,
        requirement_code: "REQ-13",
        name: "长客户需求",
        customer_id: 22,
        customer_name: longCustomer,
        customer_code: "KH000013",
        business_type: "标注",
        confidentiality_level: "",
        status: "DRAFT",
        version: 1,
      }],
    },
  });
  const { container } = render(<RequirementsList navigate={vi.fn()} />);
  const name = await screen.findByText(longCustomer);
  expect(name).toHaveClass("requirement-customer-name");
  const cols = Array.from(container.querySelectorAll("colgroup col"));
  expect(cols.some(col => (col as HTMLElement).style.width === "240px")).toBe(true);
  fireEvent.mouseOver(name);
  expect(await screen.findByRole("tooltip")).toHaveTextContent(longCustomer);
});
