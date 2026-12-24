import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  Button,
  Drawer,
  Dropdown,
  Layout,
  Menu,
  Space,
  type MenuProps,
} from "antd";
import { AppBreadcrumbs, type AppBreadcrumbItem } from "./AppBreadcrumbs";
import { PersonAvatar } from "../data/PersonAvatar";
import { pearlBlueTokens } from "../theme/palette";

export interface NavigationItem {
  key: string;
  label: string;
  icon?: ReactNode;
  children?: NavigationItem[];
}

interface Props {
  title: string;
  logoSrc?: string;
  wordmarkSrc?: string;
  currentLabel?: string;
  breadcrumbs?: AppBreadcrumbItem[];
  displayName: string;
  avatarUrl?: string | null;
  items: NavigationItem[];
  activeKey: string;
  routePath?: string;
  onNavigate: (key: string) => void;
  onLogout: () => void;
  logoutLoading?: boolean;
  headerActions?: ReactNode;
  userMenuItems?: NavigationItem[];
  children: ReactNode;
}

export function AppShell({
  title,
  logoSrc,
  wordmarkSrc,
  currentLabel,
  breadcrumbs,
  displayName,
  avatarUrl,
  items,
  activeKey,
  routePath,
  onNavigate,
  onLogout,
  logoutLoading,
  headerActions,
  userMenuItems = [],
  children,
}: Props) {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const sidebarNavRef = useRef<HTMLElement | null>(null);
  const requiredOpenKeys = findAncestors(items, activeKey) ?? [];
  const menuContext = JSON.stringify([routePath ?? activeKey, activeKey, navigationKeys(items)]);
  const [menuState, setMenuState] = useState(() => ({
    context: menuContext,
    openKeys: requiredOpenKeys,
  }));
  let openKeys = menuState.openKeys;
  if (menuState.context !== menuContext) {
    openKeys = [...new Set([...openKeys, ...requiredOpenKeys])];
    setMenuState({ context: menuContext, openKeys });
  }
  const openKeysKey = openKeys.join("\0");

  useEffect(() => {
    const nav = sidebarNavRef.current;
    if (!nav) return;

    let scrollTimer: number | undefined;
    const syncScrollEdges = () => syncSidebarScrollEdges(nav);

    const handleScroll = () => {
      syncScrollEdges();
      nav.dataset.scrolling = "true";
      window.clearTimeout(scrollTimer);
      scrollTimer = window.setTimeout(() => {
        delete nav.dataset.scrolling;
      }, 700);
    };

    syncScrollEdges();
    nav.addEventListener("scroll", handleScroll, { passive: true });
    window.addEventListener("resize", syncScrollEdges, { passive: true });

    let observer: ResizeObserver | undefined;
    if (typeof ResizeObserver === "function") {
      observer = new ResizeObserver(syncScrollEdges);
      observer.observe(nav);
      if (nav.firstElementChild) {
        observer.observe(nav.firstElementChild);
      }
    }

    return () => {
      window.clearTimeout(scrollTimer);
      delete nav.dataset.scrolling;
      nav.removeEventListener("scroll", handleScroll);
      window.removeEventListener("resize", syncScrollEdges);
      observer?.disconnect();
    };
  }, [collapsed]);

  useEffect(() => {
    const nav = sidebarNavRef.current;
    if (!nav) return;
    syncSidebarScrollEdges(nav);
    const frameId = window.requestAnimationFrame(() => syncSidebarScrollEdges(nav));
    return () => window.cancelAnimationFrame(frameId);
  }, [menuContext, openKeysKey]);

  const renderNavigation = () => (
    <Menu
      theme="light"
      mode="inline"
      inlineIndent={14}
      selectedKeys={[activeKey]}
      openKeys={openKeys}
      onOpenChange={(keys) => setMenuState({ context: menuContext, openKeys: keys })}
      items={items.map(toMenuItem)}
      onClick={({ key }) => {
        onNavigate(key);
        setMobileOpen(false);
      }}
    />
  );
  return (
    <>
      <a className="erp-skip-link" href="#main-content">
        跳至主要内容
      </a>
      <Layout className="erp-shell">
        <div className="erp-atmosphere" aria-hidden="true" />
        <Layout.Sider
          className="erp-sidebar"
          width={pearlBlueTokens.layout.sidebar}
          collapsedWidth={pearlBlueTokens.layout.sidebarCollapsed}
          collapsed={collapsed}
          trigger={null}
        >
          <div className="erp-brand">
            {wordmarkSrc ? (
              <img
                className={collapsed && logoSrc ? "erp-brand-logo" : "erp-brand-wordmark"}
                src={collapsed && logoSrc ? logoSrc : wordmarkSrc}
                alt={title}
              />
            ) : logoSrc ? (
              <>
                <img className="erp-brand-logo" src={logoSrc} alt={collapsed ? title : ""} />
                {!collapsed && <span>{title}</span>}
              </>
            ) : title}
          </div>
          <nav
            ref={sidebarNavRef}
            className="erp-sidebar-nav"
            aria-label="主要导航"
          >
            {renderNavigation()}
          </nav>
          <div className="erp-sidebar-footer">
            <Button
              className="erp-collapse"
              type="text"
              onClick={() => setCollapsed(!collapsed)}
              aria-label={collapsed ? "展开侧栏" : "折叠侧栏"}
            >
              {collapsed ? "展开" : "折叠侧栏"}
            </Button>
          </div>
        </Layout.Sider>
        <Drawer
          title={wordmarkSrc ? (
            <img className="erp-brand-wordmark" src={wordmarkSrc} alt={title} />
          ) : logoSrc ? (
            <Space>
              <img className="erp-brand-logo" src={logoSrc} alt="" />
              <span>{title}</span>
            </Space>
          ) : title}
          className="erp-mobile-navigation"
          placement="left"
          open={mobileOpen}
          onClose={() => setMobileOpen(false)}
          styles={{ body: { padding: 0, background: "var(--mmos-sidebar)" } }}
        >
          <nav aria-label="移动端导航">{renderNavigation()}</nav>
        </Drawer>
        <Layout className="erp-main">
          <Layout.Header className="erp-topbar">
            <span className="erp-topbar-ribbons" aria-hidden="true" />
            <div className="erp-topbar-start">
              <Button
                className="erp-mobile-menu"
                onClick={() => setMobileOpen(true)}
              >
                打开导航
              </Button>
              <AppBreadcrumbs
                items={breadcrumbs ?? [{ label: title, href: "/" }, ...(currentLabel ? [{ label: currentLabel }] : [])]}
                onNavigate={onNavigate}
              />
            </div>
            <div className="erp-topbar-end">
              {headerActions && (
                <>
                  <div className="erp-topbar-actions">{headerActions}</div>
                  <span className="erp-topbar-divider" aria-hidden="true" />
                </>
              )}
              <Dropdown
                autoFocus
                trigger={["hover", "click"]}
                placement="bottomRight"
                open={userMenuOpen}
                onOpenChange={setUserMenuOpen}
                menu={{
                  items: [
                    ...userMenuItems.map(toMenuItem),
                    { type: "divider" },
                    { key: "erp:logout", label: logoutLoading ? "退出中…" : "退出登录", disabled: logoutLoading },
                  ],
                  onClick: ({ key }) => {
                    setUserMenuOpen(false);
                    if (key === "erp:logout") onLogout();
                    else onNavigate(key);
                  },
                }}
              >
                <Button
                  type="text"
                  className="erp-user-menu-trigger"
                  aria-label={`${displayName}的个人菜单`}
                  aria-haspopup="menu"
                  aria-expanded={userMenuOpen}
                  onKeyDownCapture={(event) => {
                    if (event.key === "ArrowDown") {
                      event.preventDefault();
                      setUserMenuOpen(true);
                    } else if (event.key === "Escape") {
                      setUserMenuOpen(false);
                    }
                  }}
                >
                  <PersonAvatar name={displayName} src={avatarUrl} />
                  <span className="erp-user-name">{displayName}</span>
                </Button>
              </Dropdown>
            </div>
          </Layout.Header>
          <Layout.Content
            id="main-content"
            tabIndex={-1}
            className="erp-content"
          >
            {children}
          </Layout.Content>
        </Layout>
      </Layout>
    </>
  );
}

type MenuItem = NonNullable<MenuProps["items"]>[number];

function toMenuItem(item: NavigationItem): MenuItem {
  return {
    key: item.key,
    label: item.label,
    icon: item.icon,
    children: item.children?.map(toMenuItem),
  };
}

function findAncestors(
  items: NavigationItem[],
  activeKey: string,
): string[] | undefined {
  for (const item of items) {
    if (item.key === activeKey) return [];
    if (item.children) {
      const childAncestors = findAncestors(item.children, activeKey);
      if (childAncestors) {
        return [item.key, ...childAncestors];
      }
    }
  }
}

function navigationKeys(items: NavigationItem[]): unknown[] {
  return items.map((item) => [
    item.key,
    item.children ? navigationKeys(item.children) : null,
  ]);
}

function syncSidebarScrollEdges(nav: HTMLElement) {
  const hasTop = nav.scrollTop > 2;
  const hasBottom = nav.scrollHeight - nav.scrollTop - nav.clientHeight > 2;
  if (hasTop) nav.dataset.scrollTop = "true";
  else delete nav.dataset.scrollTop;
  if (hasBottom) nav.dataset.scrollBottom = "true";
  else delete nav.dataset.scrollBottom;
}
