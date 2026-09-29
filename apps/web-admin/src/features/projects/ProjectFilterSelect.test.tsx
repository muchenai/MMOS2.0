import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ProjectFilterSelect } from "./ProjectFilterSelect";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

it("loads visible project choices and returns the selected value", async () => {
  get.mockResolvedValue({
    data: { count: 1, items: [{ value: "高", label: "高" }] },
    response: new Response(),
  });
  const onChange = vi.fn();
  render(<ProjectFilterSelect kind="risk" label="风险等级" onChange={onChange} />);
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "风险等级" }));
  await screen.findByRole("option", { name: "高" });
  fireEvent.click(screen.getAllByText("高").find((item) => item.classList.contains("ant-select-item-option-content"))!);
  expect(onChange).toHaveBeenCalledWith("高");
});
