import { useState, type ReactNode } from "react";
import {
  Avatar,
  Button,
  Drawer,
  Dropdown,
  Layout,
  Menu,
  Space,
  Typography,
  type MenuProps,
} from "antd";

export interface NavigationItem {
  key: string;
  label: string;
  icon?: ReactNode;
  children?: NavigationItem[];
}

interface Props {
  title: string;
  logoSrc?: string;
  currentLabel?: string;
  displayName: string;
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
  currentLabel,
  displayName,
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

  const renderNavigation = () => (
    <Menu
      theme="dark"
      mode="inline"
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
        <Layout.Sider
          className="erp-sidebar"
          width={248}
          collapsedWidth={72}
          collapsed={collapsed}
          trigger={null}
        >
          <div className="erp-brand">
            {logoSrc ? (
              <>
                <img className="erp-brand-logo" src={logoSrc} alt={collapsed ? title : ""} />
                {!collapsed && <span>{title}</span>}
              </>
            ) : collapsed ? "ERP" : title}
          </div>
          <nav aria-label="主要导航">{renderNavigation()}</nav>
          <Button
            className="erp-collapse"
            type="text"
            onClick={() => setCollapsed(!collapsed)}
            aria-label={collapsed ? "展开侧栏" : "折叠侧栏"}
          >
            {collapsed ? "展开" : "折叠侧栏"}
          </Button>
        </Layout.Sider>
        <Drawer
          title={logoSrc ? (
            <Space>
              <img className="erp-brand-logo" src={logoSrc} alt="" />
              <span>{title}</span>
            </Space>
          ) : title}
          className="erp-mobile-navigation"
          placement="left"
          open={mobileOpen}
          onClose={() => setMobileOpen(false)}
          styles={{ body: { padding: 0, background: "#0f1b33" } }}
        >
          <nav aria-label="移动端导航">{renderNavigation()}</nav>
        </Drawer>
        <Layout className="erp-main">
          <Layout.Header className="erp-topbar">
            <Space>
              <Button
                className="erp-mobile-menu"
                onClick={() => setMobileOpen(true)}
              >
                打开导航
              </Button>
              <div className="erp-breadcrumbs" aria-label="当前位置">
                <Typography.Text type="secondary">{title}</Typography.Text>
                {currentLabel && (
                  <>
                    <span aria-hidden>/</span>
                    <Typography.Text strong>{currentLabel}</Typography.Text>
                  </>
                )}
              </div>
            </Space>
            <Space>
              {headerActions}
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
                  <Avatar aria-hidden>{displayName.slice(0, 1)}</Avatar>
                  <span className="erp-user-name">{displayName}</span>
                </Button>
              </Dropdown>
            </Space>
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
