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
