import { createEvent, fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AppShell } from "@enterprise-erp/ui";

describe("AppShell", () => {
  it("keeps a brand-only breadcrumb navigable for an unknown route", () => {
    const navigate = vi.fn();

    render(
      <AppShell
        title="MMOS 2.0"
        breadcrumbs={[{ label: "Enterprise ERP", href: "/" }]}
        displayName="测试员工"
        items={[]}
        activeKey="/unknown"
        onNavigate={navigate}
        onLogout={vi.fn()}
      >
        <p>内容</p>
      </AppShell>,
    );

    const breadcrumb = screen.getByRole("navigation", { name: "当前位置" });
    const homeLink = within(breadcrumb).getByRole("link", { name: "Enterprise ERP" });
    expect(homeLink).toHaveAttribute("href", "/");
    expect(within(breadcrumb).queryByText("Enterprise ERP", { selector: "[aria-current='page']" })).not.toBeInTheDocument();

    fireEvent.click(homeLink);
    expect(navigate).toHaveBeenCalledExactlyOnceWith("/");
  });

  it("renders semantic breadcrumb links and navigates on an ordinary click", () => {
    const navigate = vi.fn();

    render(
      <AppShell
        title="MMOS 2.0"
        breadcrumbs={[
          { label: "Enterprise ERP", href: "/" },
          { label: "需求列表", href: "/requirements" },
          { label: "创建需求" },
        ]}
        displayName="测试员工"
        items={[{ key: "/requirements", label: "需求列表" }]}
        activeKey="/requirements"
        onNavigate={navigate}
        onLogout={vi.fn()}
      >
        <p>内容</p>
      </AppShell>,
    );

    const breadcrumb = screen.getByRole("navigation", { name: "当前位置" });
    expect(within(breadcrumb).getByRole("link", { name: "Enterprise ERP" })).toHaveAttribute("href", "/");
    const requirementsLink = within(breadcrumb).getByRole("link", { name: "需求列表" });
    expect(requirementsLink).toHaveAttribute("href", "/requirements");
    expect(within(breadcrumb).queryByRole("link", { name: "创建需求" })).not.toBeInTheDocument();
    expect(within(breadcrumb).getByText("创建需求")).toHaveAttribute("aria-current", "page");

    fireEvent.click(requirementsLink);
    expect(navigate).toHaveBeenCalledExactlyOnceWith("/requirements");
  });

  it("leaves a modified breadcrumb click to the browser", () => {
    const navigate = vi.fn();

    render(
      <AppShell
        title="MMOS 2.0"
        breadcrumbs={[
          { label: "Enterprise ERP", href: "/" },
          { label: "需求列表", href: "/requirements" },
          { label: "创建需求" },
        ]}
        displayName="测试员工"
        items={[]}
        activeKey="/requirements"
        onNavigate={navigate}
        onLogout={vi.fn()}
      >
        <p>内容</p>
      </AppShell>,
    );

    const breadcrumb = screen.getByRole("navigation", { name: "当前位置" });
    const requirementsLink = within(breadcrumb).getByRole("link", { name: "需求列表" });
    const clickEvent = createEvent.click(requirementsLink, { ctrlKey: true });
    fireEvent(requirementsLink, clickEvent);
    expect(clickEvent.defaultPrevented).toBe(false);
    expect(navigate).not.toHaveBeenCalled();
  });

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
      { key: "hr-management", label: "人事管理", children: [{ key: "/people", label: "人员主库" }] },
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

    fireEvent.click(within(desktop).getByText("人事管理"));
    expect(within(desktop).getByText("人事管理").closest("li")).toHaveClass("ant-menu-submenu-open");
    rerender(<AppShell {...props} items={items} activeKey="/people">内容</AppShell>);
    rerender(<AppShell {...props} items={items} activeKey="/trials">内容</AppShell>);
    expect(within(desktop).getByText("人事管理").closest("li")).toHaveClass("ant-menu-submenu-open");
    expect(within(desktop).getByText("项目管理").closest("li")).toHaveClass("ant-menu-submenu-open");
  });

  it("honors a desktop collapse until the route or capability menu changes", () => {
    const projectItems = [{
      key: "project-center",
      label: "项目中心",
      children: [{
        key: "project-management",
        label: "项目管理",
        children: [{ key: "/trials", label: "试标管理" }],
      }],
    }];
    const props = {
      title: "ERP",
      displayName: "测试员工",
      onNavigate: vi.fn(),
      onLogout: vi.fn(),
    };
    const { rerender } = render(
      <AppShell {...props} items={projectItems} activeKey="/trials">内容</AppShell>,
    );
    const desktop = screen.getByRole("navigation", { name: "主要导航" });

    fireEvent.click(within(desktop).getByText("项目管理"));
    expect(within(desktop).getByText("项目管理").closest("li")).not.toHaveClass("ant-menu-submenu-open");
    rerender(<AppShell {...props} items={[...projectItems]} activeKey="/trials">内容</AppShell>);
    expect(within(desktop).getByText("项目管理").closest("li")).not.toHaveClass("ant-menu-submenu-open");

    rerender(<AppShell {...props} items={projectItems} activeKey="/people">内容</AppShell>);
    rerender(<AppShell {...props} items={projectItems} activeKey="/trials">内容</AppShell>);
    expect(within(desktop).getByText("项目管理").closest("li")).toHaveClass("ant-menu-submenu-open");

    fireEvent.click(within(desktop).getByText("项目管理"));
    expect(within(desktop).getByText("项目管理").closest("li")).not.toHaveClass("ant-menu-submenu-open");
    rerender(<AppShell {...props} items={[...projectItems, { key: "/people", label: "人员主库" }]} activeKey="/trials">内容</AppShell>);
    expect(within(desktop).getByText("项目管理").closest("li")).toHaveClass("ant-menu-submenu-open");
  });

  it("lets the active project group stay collapsed in the mobile drawer", () => {
    const items = [{
      key: "project-center",
      label: "项目中心",
      children: [{
        key: "project-management",
        label: "项目管理",
        children: [{ key: "/trials", label: "试标管理" }],
      }],
    }];
    const props = {
      title: "ERP",
      displayName: "测试员工",
      onNavigate: vi.fn(),
      onLogout: vi.fn(),
    };
    const { rerender } = render(
      <AppShell {...props} items={items} activeKey="/trials">内容</AppShell>,
    );
    fireEvent.click(screen.getByRole("button", { name: "打开导航" }));
    const mobile = screen.getByRole("navigation", { name: "移动端导航" });

    fireEvent.click(within(mobile).getByText("项目中心"));
    expect(within(mobile).getByText("项目中心").closest("li")).not.toHaveClass("ant-menu-submenu-open");
    rerender(<AppShell {...props} items={items} activeKey="/trials">内容</AppShell>);
    expect(within(mobile).getByText("项目中心").closest("li")).not.toHaveClass("ant-menu-submenu-open");
    rerender(<AppShell {...props} items={items} activeKey="/people">内容</AppShell>);
    rerender(<AppShell {...props} items={items} activeKey="/trials">内容</AppShell>);
    expect(within(mobile).getByText("项目中心").closest("li")).toHaveClass("ant-menu-submenu-open");
  });

  it("reopens ancestors when a detail route changes under the same selected menu item", () => {
    const items = [{
      key: "project-center",
      label: "项目中心",
      children: [{
        key: "project-management",
        label: "项目管理",
        children: [{ key: "/trials", label: "试标管理" }],
      }],
    }];
    const props = {
      title: "ERP",
      displayName: "测试员工",
      items,
      activeKey: "/trials",
      onNavigate: vi.fn(),
      onLogout: vi.fn(),
    };
    const { rerender } = render(
      <AppShell {...props} routePath="/trials/12">内容</AppShell>,
    );
    const desktop = screen.getByRole("navigation", { name: "主要导航" });

    fireEvent.click(within(desktop).getByText("项目管理"));
    expect(within(desktop).getByText("项目管理").closest("li")).not.toHaveClass("ant-menu-submenu-open");
    rerender(<AppShell {...props} routePath="/trials/12">内容</AppShell>);
    expect(within(desktop).getByText("项目管理").closest("li")).not.toHaveClass("ant-menu-submenu-open");
    rerender(<AppShell {...props} routePath="/trials/13">内容</AppShell>);
    expect(within(desktop).getByText("项目管理").closest("li")).toHaveClass("ant-menu-submenu-open");
  });
});
