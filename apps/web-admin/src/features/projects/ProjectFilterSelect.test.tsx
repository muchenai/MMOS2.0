import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { expect, it, vi } from "vitest";
import { ProjectFilterSelect } from "./ProjectFilterSelect";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

it("loads visible project choices and returns selected values", async () => {
  get.mockResolvedValue({
    data: { count: 1, items: [{ value: "高", label: "高" }] },
    response: new Response(),
  });
  function Harness() {
    const [value, setValue] = useState<string[]>([]);
    return <ProjectFilterSelect kind="risk" label="风险等级" value={value} onChange={next => setValue(next ?? [])} />;
  }
  render(<Harness />);
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "风险等级" }));
  await screen.findByRole("option", { name: "高" });
  fireEvent.click(screen.getAllByText("高").find((item) => item.classList.contains("ant-select-item-option-content"))!);
  expect(screen.getByRole("option", { name: "高" })).toHaveAttribute("aria-selected", "true");
});

it("retains a selected option when a later search no longer returns it", async () => {
  get.mockImplementation(async (_path: string, options?: { params?: { query?: { search?: string } } }) => ({
    data: options?.params?.query?.search ? { count: 1, items: [{ value: "中", label: "中" }] } : {
      count: 2,
      items: [{ value: "高", label: "高" }, { value: "中", label: "中" }],
    },
    response: new Response(),
  }));
  function Harness() {
    const [value, setValue] = useState<string[]>([]);
    const [selectedOptions, setSelectedOptions] = useState<{ value: string; label: string }[]>([]);
    return <ProjectFilterSelect
      kind="risk"
      label="风险等级"
      value={value}
      selectedOptions={selectedOptions}
      onChange={(next, options) => { setValue(next ?? []); setSelectedOptions(options ?? []); }}
    />;
  }
  render(<Harness />);
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "风险等级" }));
  await screen.findByRole("option", { name: "高" });
  fireEvent.click(screen.getAllByText("高").find((item) => item.classList.contains("ant-select-item-option-content"))!);
  const search = screen.getByRole("combobox", { name: "风险等级" });
  fireEvent.change(search, { target: { value: "中" } });
  expect(screen.getByRole("option", { name: "高" })).toHaveAttribute("aria-selected", "true");
});
