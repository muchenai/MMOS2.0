import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { clickableRow } from "@mmos/ui";
import { createPortal } from "react-dom";

describe("clickable table rows", () => {
  function setup() {
    const open = vi.fn();
    const action = vi.fn();
    render(<table><tbody><tr {...clickableRow(open)}><td>项目名称</td><td>
      <button onClick={action}><span>审核</span></button><a href="#attachment">附件</a>
      <input aria-label="选择" type="checkbox" /><span role="button" tabIndex={0}>复制</span>
      <span data-row-click-ignore>阶段</span>
    </td></tr></tbody></table>);
    return { open, action, row: screen.getByRole("row") };
  }
  it("opens from a normal cell or row whitespace", () => {
    const { open, row } = setup();
    fireEvent.click(screen.getByText("项目名称"));
    fireEvent.click(row);
    expect(open).toHaveBeenCalledTimes(2);
  });
  it("leaves nested controls and explicit opt-outs independent", () => {
    const { open, action } = setup();
    for (const label of ["审核", "附件", "复制", "阶段"]) fireEvent.click(screen.getByText(label));
    fireEvent.click(screen.getByRole("checkbox"));
    expect(action).toHaveBeenCalledTimes(1);
    expect(open).not.toHaveBeenCalled();
  });
  it("does not navigate when selecting text or using a modified click", () => {
    const { open, row } = setup();
    const selection = window.getSelection()!;
    const range = document.createRange();
    range.selectNodeContents(screen.getByText("项目名称"));
    selection.addRange(range);
    fireEvent.click(row);
    selection.removeAllRanges();
    fireEvent.click(row, { ctrlKey: true });
    fireEvent.click(row, { button: 1 });
    expect(open).not.toHaveBeenCalled();
  });
  it("supports Enter on the row without intercepting control keys", () => {
    const { open, row } = setup();
    expect(row).toHaveAttribute("tabindex", "0");
    fireEvent.keyDown(row, { key: "Enter" });
    fireEvent.keyDown(screen.getByText("审核"), { key: "Enter" });
    expect(open).toHaveBeenCalledTimes(1);
    fireEvent.keyDown(row, { key: "Enter", repeat: true });
    expect(open).toHaveBeenCalledTimes(1);
  });
  it("ignores portal clicks that bubble through the row in React", () => {
    const open = vi.fn();
    render(<table><tbody><tr {...clickableRow(open)}><td>
      {createPortal(<div>弹窗正文</div>, document.body)}
    </td></tr></tbody></table>);
    fireEvent.click(screen.getByText("弹窗正文"));
    expect(open).not.toHaveBeenCalled();
  });
  it.each(["ctrlKey", "metaKey", "shiftKey", "altKey"])("ignores Enter with %s", (modifier) => {
    const { open, row } = setup();
    fireEvent.keyDown(row, { key: "Enter", [modifier]: true });
    expect(open).not.toHaveBeenCalled();
  });
});
