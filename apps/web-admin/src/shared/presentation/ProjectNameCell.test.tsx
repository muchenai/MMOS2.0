import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectNameCell, clickableRow } from "@mmos/ui";

const name = "超长项目名称-".repeat(30) + "末尾完整内容";

afterEach(() => vi.unstubAllGlobals());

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

  it("opens a touch-accessible full name panel without navigation and closes it", async () => {
    const open = vi.fn();
    render(<table><tbody><tr {...clickableRow(open)}><td><ProjectNameCell name={name} onClick={open} /></td></tr></tbody></table>);
    const expand = screen.getByRole("button", { name: "查看项目全名" });
    fireEvent.click(expand);
    const panel = await screen.findByRole("region", { name: "项目全名" });
    expect(panel).toHaveTextContent(name);
    expect(expand).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(within(panel).getByRole("button", { name: "关闭全文" }));
    await waitFor(() => expect(screen.queryByRole("region", { name: "项目全名" })).not.toBeInTheDocument());
    expect(open).not.toHaveBeenCalled();
    expect(expand).toHaveFocus();
  });

  it("copies the full name independently of navigation even without onClick", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    const rowOpen = vi.fn();
    render(<table><tbody><tr {...clickableRow(rowOpen)}><td><ProjectNameCell name={name} subtitle="补充信息" /></td></tr></tbody></table>);
    fireEvent.click(screen.getByRole("button", { name: "查看项目全名" }));
    const panel = await screen.findByRole("region", { name: "项目全名" });
    fireEvent.click(within(panel).getByRole("button", { name: /复制/ }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(name));
    expect(rowOpen).not.toHaveBeenCalled();
    expect(screen.getByText("补充信息")).toBeInTheDocument();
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
