import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectNameCell, clickableRow } from "@mmos/ui";

const name = "超长项目名称-".repeat(30) + "末尾完整内容";

const originalExecCommand = Object.getOwnPropertyDescriptor(document, "execCommand");
afterEach(() => {
  vi.unstubAllGlobals();
  if (originalExecCommand) Object.defineProperty(document, "execCommand", originalExecCommand);
  else Reflect.deleteProperty(document, "execCommand");
});

describe("project name access", () => {
  it("shows the entire name when the navigation control receives keyboard focus", async () => {
    render(<ProjectNameCell name={name} onClick={() => {}} />);
    fireEvent.focus(screen.getByRole("button", { name }));
    expect(await screen.findByRole("tooltip")).toHaveTextContent(name);
  });

  it("shows the entire name on hover", async () => {
    render(<ProjectNameCell name={name} />);
    fireEvent.mouseOver(screen.getByText(name));
    expect(await screen.findByRole("tooltip")).toHaveTextContent(name);
  });

  it("copies the full name directly without navigating the row", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    const rowOpen = vi.fn();
    render(<table><tbody><tr {...clickableRow(rowOpen)}><td><ProjectNameCell name={name} subtitle="补充信息" /></td></tr></tbody></table>);
    fireEvent.click(screen.getByRole("button", { name: "复制项目名称" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(name));
    expect(rowOpen).not.toHaveBeenCalled();
    expect(screen.queryByText("全文")).not.toBeInTheDocument();
    expect(screen.getByText("补充信息")).toBeInTheDocument();
  });

  it("supports HTTP clipboard fallback and preserves button focus", async () => {
    vi.stubGlobal("navigator", {});
    const copy = vi.fn(() => true);
    Object.defineProperty(document, "execCommand", { configurable: true, value: copy });
    render(<ProjectNameCell name={name} />);
    const button = screen.getByRole("button", { name: "复制项目名称" });
    button.focus();
    fireEvent.click(button);
    await waitFor(() => expect(copy).toHaveBeenCalledWith("copy"));
    expect(button).toHaveFocus();
    expect(document.querySelector("textarea")).toBeNull();
  });

  it("reports failed copying without claiming success", async () => {
    vi.stubGlobal("navigator", { clipboard: { writeText: vi.fn().mockRejectedValue(new Error("denied")) } });
    Object.defineProperty(document, "execCommand", { configurable: true, value: vi.fn(() => false) });
    render(<ProjectNameCell name={name} />);
    fireEvent.click(screen.getByRole("button", { name: "复制项目名称" }));
    expect(await screen.findByRole("status")).toHaveTextContent("复制失败");
    expect(screen.queryByText("已复制")).not.toBeInTheDocument();
  });

  it.each(["", "   ", "—", "--", "-"])("does not copy placeholder %s", value => {
    render(<ProjectNameCell name={value} />);
    expect(screen.queryByRole("button", { name: /复制/ })).not.toBeInTheDocument();
  });

  it("keeps the original name action independent of its row", () => {
    const open = vi.fn();
    const rowOpen = vi.fn();
    render(<table><tbody><tr {...clickableRow(rowOpen)}><td><ProjectNameCell name={name} icon={<span>图标</span>} onClick={open} /></td></tr></tbody></table>);
    fireEvent.click(screen.getByRole("button", { name }));
    expect(open).toHaveBeenCalledTimes(1);
    expect(rowOpen).not.toHaveBeenCalled();
  });

  it("lets a static name use the surrounding row action", () => {
    const open = vi.fn();
    render(<table><tbody><tr {...clickableRow(open)}><td><ProjectNameCell name={name} /></td></tr></tbody></table>);
    fireEvent.click(screen.getByText(name));
    expect(open).toHaveBeenCalledTimes(1);
  });
});
