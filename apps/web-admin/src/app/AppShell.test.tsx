import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AppShell } from "@enterprise-erp/ui";

describe("AppShell", () => {
  it("renders grouped navigation and reports the selected child path", () => {
    const navigate = vi.fn();

    render(
      <AppShell
        title="MMOS 2.0"
        currentLabel="项目主库"
        displayName="测试员工"
        items={[
          { key: "/", label: "工作台" },
          {
            key: "project-center",
            label: "项目中心",
            children: [{ key: "/projects", label: "项目主库" }],
          },
        ]}
        activeKey="/projects"
        onNavigate={navigate}
        onLogout={vi.fn()}
      >
        <p>内容</p>
      </AppShell>,
    );

    fireEvent.click(screen.getByRole("menuitem", { name: "项目主库" }));
    expect(navigate).toHaveBeenCalledWith("/projects");
    expect(screen.getByText("项目中心")).toBeInTheDocument();
    expect(screen.getByText("项目主库", { selector: "strong" })).toBeInTheDocument();
  });

  it("expands both ancestors for a deep project route on desktop and mobile", () => {
    const items = [{
      key: "project-center",
      label: "项目中心",
      children: [{
        key: "project-management",
        label: "项目管理",
        children: [{ key: "/trials", label: "试标管理" }],
      }],
    }];
    render(
      <AppShell
        title="ERP"
        displayName="测试员工"
        items={items}
        activeKey="/trials"
        onNavigate={vi.fn()}
        onLogout={vi.fn()}
      >
        <p>内容</p>
      </AppShell>,
    );

    const desktop = screen.getByRole("navigation", { name: "主要导航" });
    expect(within(desktop).getByText("项目中心").closest("li")).toHaveClass("ant-menu-submenu-open");
    expect(within(desktop).getByText("项目管理").closest("li")).toHaveClass("ant-menu-submenu-open");
    expect(within(desktop).getByRole("menuitem", { name: "试标管理" })).toHaveClass("ant-menu-item-selected");

    fireEvent.click(screen.getByRole("button", { name: "打开导航" }));
    const mobile = screen.getByRole("navigation", { name: "移动端导航" });
    expect(within(mobile).getByText("项目中心").closest("li")).toHaveClass("ant-menu-submenu-open");
    expect(within(mobile).getByText("项目管理").closest("li")).toHaveClass("ant-menu-submenu-open");
    expect(within(mobile).getByRole("menuitem", { name: "试标管理" })).toHaveClass("ant-menu-item-selected");
  });

  it("opens ancestors after capabilities arrive and preserves manually opened groups across route changes", () => {
    const items = [
      {
        key: "project-center",
        label: "项目中心",
        children: [{
          key: "project-management",
          label: "项目管理",
          children: [{ key: "/trials", label: "试标管理" }],
        }],
      },
      { key: "base-data", label: "基础数据", children: [{ key: "/people", label: "人员维护" }] },
    ];
    const props = {
      title: "ERP",
      displayName: "测试员工",
      onNavigate: vi.fn(),
      onLogout: vi.fn(),
    };
    const { rerender } = render(<AppShell {...props} items={[]} activeKey="/trials">内容</AppShell>);

    rerender(<AppShell {...props} items={items} activeKey="/trials">内容</AppShell>);
    const desktop = screen.getByRole("navigation", { name: "主要导航" });
    expect(within(desktop).getByText("项目中心").closest("li")).toHaveClass("ant-menu-submenu-open");
    expect(within(desktop).getByText("项目管理").closest("li")).toHaveClass("ant-menu-submenu-open");

    fireEvent.click(within(desktop).getByText("基础数据"));
    expect(within(desktop).getByText("基础数据").closest("li")).toHaveClass("ant-menu-submenu-open");
    rerender(<AppShell {...props} items={items} activeKey="/people">内容</AppShell>);
    rerender(<AppShell {...props} items={items} activeKey="/trials">内容</AppShell>);
    expect(within(desktop).getByText("基础数据").closest("li")).toHaveClass("ant-menu-submenu-open");
    expect(within(desktop).getByText("项目管理").closest("li")).toHaveClass("ant-menu-submenu-open");
  });
});
