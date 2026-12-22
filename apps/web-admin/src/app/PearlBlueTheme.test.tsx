import { fireEvent, render, screen, within } from "@testing-library/react";
import { Button, Modal, Select, Tag, theme } from "antd";
import { AppShell, DateInput } from "@mmos/ui";
import { describe, expect, it, vi } from "vitest";
import { AppProviders } from "./AppProviders";

// JSDOM does not resolve Ant Design 6's CSS custom properties. Read the actual
// ConfigProvider context here; browser tests verify the rendered component CSS.
function ThemeConsumer() {
  const { token } = theme.useToken();
  return <span style={{ color: token.colorTextLightSolid, background: token.colorPrimary }}>主题色</span>;
}

function contrast(foreground: string, background: string) {
  const luminance = (color: string) => {
    const channels = color.startsWith("#")
      ? color.slice(1).match(/../g)!.map(channel => parseInt(channel, 16))
      : color.match(/\d+(?:\.\d+)?/g)!.slice(0, 3).map(Number);
    const linear = channels.map(channel => {
      const value = channel / 255;
      return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
    });
    return linear[0] * 0.2126 + linear[1] * 0.7152 + linear[2] * 0.0722;
  };
  const values = [luminance(foreground), luminance(background)].sort((a, b) => b - a);
  return (values[0] + 0.05) / (values[1] + 0.05);
}

describe("Pearl Blue theme", () => {
  it("provides global readable surface and status colors outside the app container", () => {
    render(<AppProviders><Tag color="success">已完成</Tag></AppProviders>);
    const root = getComputedStyle(document.documentElement);
    const value = (name: string) => root.getPropertyValue(name).trim();
    expect(value("--mmos-bg")).toBe("#F4F8FE");
    expect(value("--mmos-sidebar")).toBe("#F7FAFF");
    expect(value("--mmos-sidebar-width")).toBe("240px");
    expect(contrast(value("--mmos-control-border"), value("--mmos-surface"))).toBeGreaterThanOrEqual(3);
    for (const background of ["--mmos-surface", "--mmos-subtle", "--mmos-bg", "--mmos-sidebar"]) {
      expect(contrast(value("--mmos-muted"), value(background))).toBeGreaterThanOrEqual(4.5);
    }
    for (const tone of ["neutral", "blue", "green", "amber", "red", "purple", "cyan", "orange"]) {
      expect(contrast(value(`--status-${tone}-text`), value(`--status-${tone}-bg`))).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("renders readable blue primary actions while retaining disabled and loading states", () => {
    render(<AppProviders>
      <Button type="primary">保存</Button>
      <Button disabled>不可编辑</Button>
      <Button loading>正在保存</Button>
      <ThemeConsumer />
    </AppProviders>);
    const action = screen.getByRole("button", { name: /^保\s*存$/ });
    const style = getComputedStyle(screen.getByText("主题色"));
    expect(action).toBeEnabled();
    expect(style.backgroundColor).toBe("rgb(34, 104, 232)");
    expect(contrast(style.color, style.backgroundColor)).toBeGreaterThanOrEqual(4.5);
    expect(screen.getByRole("button", { name: "不可编辑" })).toBeDisabled();
    expect(screen.getByRole("button", { name: /正在保存/ })).toHaveClass("ant-btn-loading");
  });

  it("keeps real select, date and modal portals usable with the shared theme", async () => {
    render(<AppProviders>
      <Modal open title="确认保存" footer={null}>
        <Select aria-label="项目负责人" options={[{ value: "lin", label: "林清" }]} />
        <DateInput aria-label="开始日期" />
        <Button type="primary">确认</Button><ThemeConsumer />
      </Modal>
    </AppProviders>);
    const dialog = screen.getByRole("dialog");
    expect(dialog.closest(".ant-app")).toBeNull();
    expect(within(dialog).getByRole("button", { name: /^确\s*认$/ })).toBeEnabled();
    expect(getComputedStyle(within(dialog).getByText("主题色")).backgroundColor).toBe("rgb(34, 104, 232)");
    fireEvent.mouseDown(screen.getByRole("combobox", { name: "项目负责人" }));
    fireEvent.click(await screen.findByText("林清", { selector: ".ant-select-item-option-content" }));
    expect(screen.getByRole("combobox", { name: "项目负责人" }).closest(".ant-select")).toHaveTextContent("林清");
    fireEvent.click(screen.getByRole("textbox", { name: "开始日期" }));
    expect(await screen.findByText("今天")).toBeInTheDocument();
  });

  it("uses light navigation on both surfaces and preserves the keyboard user menu", async () => {
    render(<AppProviders><AppShell title="MMOS" displayName="陈宁" activeKey="/projects"
      items={[{ key: "/projects", label: "项目主库" }]} onNavigate={vi.fn()} onLogout={vi.fn()} logoutLoading>
      内容
    </AppShell></AppProviders>);
    const desktop = screen.getByRole("navigation", { name: "主要导航" });
    expect(within(desktop).getByRole("menu")).toHaveClass("ant-menu-light");
    fireEvent.click(screen.getByRole("button", { name: "打开导航" }));
    expect(within(screen.getByRole("navigation", { name: "移动端导航" })).getByRole("menu")).toHaveClass("ant-menu-light");
    fireEvent.keyDown(screen.getByRole("button", { name: "陈宁的个人菜单" }), { key: "ArrowDown" });
    expect(await screen.findByRole("menuitem", { name: "退出中…" })).toHaveAttribute("aria-disabled", "true");
  });
});
