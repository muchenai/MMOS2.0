import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AppShell } from "@mmos/ui";

describe("AppShell", () => {
  it.each(["客户管理", "客户详情"])("emphasizes only the current %s breadcrumb, not an unlinked finance group", current => {
    render(<AppShell title="MMOS" displayName="测试员工" items={[]} activeKey="/finance/customers"
      breadcrumbs={[
        { label: "MMOS", href: "/" },
        { label: "财务" },
        ...(current === "客户详情" ? [{ label: "客户管理", href: "/finance/customers" }] : []),
        { label: current },
      ]}
      onNavigate={vi.fn()} onLogout={vi.fn()}>内容</AppShell>);
    const crumb = screen.getByRole("navigation", { name: "当前位置" });
    expect(crumb.querySelectorAll("strong")).toHaveLength(1);
    expect(crumb.querySelector("strong")).toHaveTextContent(current);
    expect(within(crumb).getByText("财务")).not.toHaveAttribute("aria-current");
    expect(crumb.querySelector('ol > li:last-child [aria-current="page"]')).toHaveTextContent(current);
  });
  it("renders real ancestor links and leaves the current breadcrumb non-interactive", () => {
    const navigate = vi.fn();
    render(<AppShell title="MMOS" displayName="测试员工" items={[]} activeKey="/projects"
      breadcrumbs={[
        { label: "MMOS", href: "/" },
        { label: "项目主库", href: "/projects" },
        { label: "项目详情", href: "/projects/12" },
        { label: "验收" },
      ]}
      onNavigate={navigate} onLogout={vi.fn()}>内容</AppShell>);
    const crumb = screen.getByRole("navigation", { name: "当前位置" });
    expect(within(crumb).getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(["/", "/projects", "/projects/12"]);
    expect(within(crumb).queryByRole("link", { name: "验收" })).not.toBeInTheDocument();
    expect(within(crumb).getByText("验收")).toHaveAttribute("aria-current", "page");
    fireEvent.click(within(crumb).getByRole("link", { name: "项目详情" }));
    expect(navigate).toHaveBeenLastCalledWith("/projects/12");
    navigate.mockClear();
    fireEvent.click(within(crumb).getByRole("link", { name: "项目主库" }), { ctrlKey: true });
    expect(navigate).not.toHaveBeenCalled();
  });
  it("keeps the supplied title when the no-logo sidebar is collapsed", () => {
    render(
      <AppShell
        title="MMOS"
        displayName="测试员工"
        items={[]}
        activeKey="/"
        onNavigate={vi.fn()}
        onLogout={vi.fn()}
      >
        内容
      </AppShell>,
    );

    fireEvent.click(screen.getByRole("button", { name: "折叠侧栏" }));
    expect(document.querySelector(".erp-brand")?.textContent).toBe("MMOS");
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

  it("renders topbar actions and user profile in separate flex groups with a divider", () => {
    const props = {
      title: "MMOS",
      displayName: "程德超",
      items: [],
      activeKey: "/",
      onNavigate: vi.fn(),
      onLogout: vi.fn(),
    };
    const { container, rerender } = render(<AppShell {...props}>内容</AppShell>);
    expect(container.querySelector(".erp-topbar-start")).not.toBeNull();
    expect(container.querySelector(".erp-topbar-end")).not.toBeNull();
    expect(container.querySelector(".erp-topbar-actions")).toBeNull();
    expect(container.querySelector(".erp-topbar-divider")).toBeNull();
    expect(within(container.querySelector(".erp-topbar-end") as HTMLElement).getByRole("button", { name: "程德超的个人菜单" })).toBeInTheDocument();

    rerender(
      <AppShell {...props} headerActions={<button type="button">待办</button>}>
        内容
      </AppShell>,
    );
    const actions = container.querySelector(".erp-topbar-actions") as HTMLElement;
    expect(actions).not.toBeNull();
    expect(within(actions).getByRole("button", { name: "待办" })).toBeInTheDocument();
    expect(container.querySelector(".erp-topbar-divider")).toHaveAttribute("aria-hidden", "true");
  });

  it("isolates sidebar scrolling inside nav, pins footer collapse action, and updates scroll cues", () => {
    vi.useFakeTimers();
    try {
      const { container } = render(
        <AppShell
          title="MMOS"
          displayName="测试员工"
          items={[{ key: "/", label: "工作台" }]}
          activeKey="/"
          onNavigate={vi.fn()}
          onLogout={vi.fn()}
        >
          内容
        </AppShell>,
      );

      const nav = screen.getByRole("navigation", { name: "主要导航" });
      expect(nav).toHaveClass("erp-sidebar-nav");
      const footer = container.querySelector(".erp-sidebar-footer") as HTMLElement;
      expect(footer).not.toBeNull();
      expect(within(footer).getByRole("button", { name: "折叠侧栏" })).toBeInTheDocument();

      Object.defineProperty(nav, "clientHeight", { configurable: true, value: 300 });
      Object.defineProperty(nav, "scrollHeight", { configurable: true, value: 700 });
      Object.defineProperty(nav, "scrollTop", { configurable: true, writable: true, value: 0 });

      fireEvent(window, new Event("resize"));
      expect(nav.dataset.scrollTop).toBeUndefined();
      expect(nav.dataset.scrollBottom).toBe("true");

      nav.scrollTop = 120;
      fireEvent.scroll(nav);
      expect(nav.dataset.scrollTop).toBe("true");
      expect(nav.dataset.scrollBottom).toBe("true");
      expect(nav.dataset.scrolling).toBe("true");

      vi.advanceTimersByTime(700);
      expect(nav.dataset.scrolling).toBeUndefined();

      nav.scrollTop = 400;
      fireEvent.scroll(nav);
      expect(nav.dataset.scrollTop).toBe("true");
      expect(nav.dataset.scrollBottom).toBeUndefined();
    } finally {
      vi.useRealTimers();
    }
  });

  it("allocates wide sidebar width and compact inline indent so 7-char level-2 payroll labels fit without truncation", () => {
    const { container } = render(
      <AppShell
        title="MMOS"
        displayName="测试员工"
        items={[
          {
            key: "payroll-management",
            label: "薪资管理",
            children: [{ key: "/payroll/coverage", label: "公积金与责任险" }],
          },
        ]}
        activeKey="/payroll/coverage"
        onNavigate={vi.fn()}
        onLogout={vi.fn()}
      >
        内容
      </AppShell>,
    );

    const sider = container.querySelector(".erp-sidebar") as HTMLElement;
    expect(sider).not.toBeNull();
    expect(sider.style.width).toBe("256px");
    const desktop = screen.getByRole("navigation", { name: "主要导航" });
    const coverageItem = within(desktop).getByRole("menuitem", { name: "公积金与责任险" });
    expect(coverageItem).toHaveTextContent("公积金与责任险");
    expect(coverageItem.style.paddingLeft).toBe("28px");
  });
});
