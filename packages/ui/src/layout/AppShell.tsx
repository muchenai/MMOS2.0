import { useState, type ReactNode } from "react";
import {
  Avatar,
  Button,
  Drawer,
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
  currentLabel?: string;
  breadcrumbs?: Array<{ label: string; href?: string }>;
  displayName: string;
  items: NavigationItem[];
  activeKey: string;
  routePath?: string;
  onNavigate: (key: string) => void;
  onLogout: () => void;
  logoutLoading?: boolean;
  headerActions?: ReactNode;
  children: ReactNode;
}

export function AppShell({
  title,
  currentLabel,
  breadcrumbs,
  displayName,
  items,
  activeKey,
  routePath,
  onNavigate,
  onLogout,
  logoutLoading,
  headerActions,
  children,
}: Props) {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const breadcrumbEntries = breadcrumbs ?? [
    { label: title },
    ...(currentLabel ? [{ label: currentLabel }] : []),
  ];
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
          <div className="erp-brand">{collapsed ? "ERP" : title}</div>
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
          title={title}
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
              <nav className="erp-breadcrumbs" aria-label="当前位置">
                {breadcrumbEntries.map((entry, index) => (
                  <span className="erp-breadcrumb-entry" key={`${index}-${entry.label}`}>
                    {index > 0 && <span aria-hidden>/</span>}
                    {index === breadcrumbEntries.length - 1 && (breadcrumbEntries.length > 1 || !entry.href) ? (
                      <strong aria-current="page">{entry.label}</strong>
                    ) : entry.href ? (
                      <a
                        href={entry.href}
                        onClick={(event) => {
                          if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
                          event.preventDefault();
                          onNavigate(entry.href!);
                        }}
                      >
                        {entry.label}
                      </a>
                    ) : (
                      <Typography.Text type="secondary">{entry.label}</Typography.Text>
                    )}
                  </span>
                ))}
              </nav>
            </Space>
            <Space>
              {headerActions}
              <Avatar aria-hidden>{displayName.slice(0, 1)}</Avatar>
              <Typography.Text className="erp-user-name">
                {displayName}
              </Typography.Text>
              <Button onClick={onLogout} loading={logoutLoading}>
                退出登录
              </Button>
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
