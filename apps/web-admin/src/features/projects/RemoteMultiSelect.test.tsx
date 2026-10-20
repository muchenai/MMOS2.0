import { useState } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { RemoteMultiSelect } from "./RemoteMultiSelect";
import type { Schema, options } from "./api";

const departed: Schema["ProjectRolePerson"] = { id: 9, name: "原负责人", employee_no: "E009", status: "INACTIVE", employment_status: "LEFT" };

it("keeps distinct same-name people selected across remote searches and sends unique IDs", async () => {
  const load = vi.fn<typeof options>(async (_kind, query) => ({ count: 40, items: query.search
    ? [{ id: 21, label: "同名人员 · E021" }, { id: 21, label: "同名人员 · E021" }]
    : [{ id: 1, label: "同名人员 · E001" }] }));
  function Picker() {
    const [value, setValue] = useState<number[]>([]);
    return <><RemoteMultiSelect id="multi" value={value} onChange={setValue} loadOptions={load} /><output>{JSON.stringify(value)}</output></>;
  }
  render(<Picker />);
  fireEvent.mouseDown(screen.getByRole("combobox"));
  fireEvent.click(await screen.findByText("同名人员 · E001", { selector: ".ant-select-item-option-content" }));
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "E021" } });
  await waitFor(() => expect(load.mock.calls.at(-1)?.[1]).toEqual({ search: "E021", offset: 0, limit: 20 }));
  expect(screen.getByText("同名人员 · E001", { selector: ".ant-select-selection-item-content" })).toBeVisible();
  expect(await screen.findAllByText("同名人员 · E021", { selector: ".ant-select-item-option-content" })).toHaveLength(1);
  fireEvent.click(screen.getByText("同名人员 · E021", { selector: ".ant-select-item-option-content" }));
  expect(screen.getByRole("status")).toHaveTextContent("[1,21]");
  expect(screen.getByText("同名人员 · E001", { selector: ".ant-select-selection-item-content" })).toBeVisible();
  expect(screen.getByText("同名人员 · E021", { selector: ".ant-select-selection-item-content" })).toBeVisible();
  expect(screen.queryByRole("button", { name: /下一页选项|上一页选项/ })).not.toBeInTheDocument();
});

it("renders saved departed people outside the first page and allows removal without offering re-addition", async () => {
  const load = vi.fn(async () => ({ count: 0, items: [] }));
  function Picker() {
    const [value, setValue] = useState<number[]>([9]);
    return <><RemoteMultiSelect value={value} onChange={setValue} initialPeople={[departed]} loadOptions={load} /><output>{JSON.stringify(value)}</output></>;
  }
  const { container } = render(<Picker />);
  expect(screen.getByText("原负责人 · E009（已离职）")).toBeVisible();
  fireEvent.click(container.querySelector(".ant-select-clear")!);
  expect(screen.getByRole("status")).toHaveTextContent("[]");
  fireEvent.mouseDown(screen.getByRole("combobox"));
  await waitFor(() => expect(load).toHaveBeenCalled());
  expect(screen.queryByText(/原负责人/)).not.toBeInTheDocument();
});

it("supports keyboard selection and removal while keeping a second saved label", async () => {
  const load = vi.fn(async () => ({ count: 1, items: [{ id: 21, label: "人员乙 · E021" }] }));
  function Picker() {
    const [value, setValue] = useState<number[]>([1]);
    return <><RemoteMultiSelect value={value} onChange={setValue} initialPeople={[{ id: 1, name: "人员甲", employee_no: "E001" }]} loadOptions={load} /><output>{JSON.stringify(value)}</output></>;
  }
  render(<Picker />);
  const input = screen.getByRole("combobox");
  fireEvent.keyDown(input, { key: "ArrowDown", keyCode: 40 });
  await screen.findByText("人员乙 · E021", { selector: ".ant-select-item-option-content" });
  fireEvent.keyDown(input, { key: "Enter", keyCode: 13 });
  expect(screen.getByRole("status")).toHaveTextContent("[1,21]");
  fireEvent.keyDown(input, { key: "Backspace", keyCode: 8 });
  expect(screen.getByRole("status")).toHaveTextContent("[1]");
  expect(screen.getByText("人员甲 · E001", { selector: ".ant-select-selection-item-content" })).toBeVisible();
});
