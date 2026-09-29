import { Suspense, useEffect, useState } from "react";
import { Alert, Badge, Button } from "antd";
import { SettingOutlined, UserOutlined } from "@ant-design/icons";
import { AppShell, PageState } from "@enterprise-erp/ui";
import { PRODUCT_NAME } from "../shared/brand";
import type { useAuthSession } from "../features/auth/useAuthSession";
import { todoApi, TODO_CHANGED } from "../features/todos/api";
import { api } from "../features/projects/api";
import { useResource } from "../features/projects/useResource";
import { buildNavigation, findNavigationLabel } from "./navigation";
import { AppRoutes } from "./AppRoutes";
import { activeNavigationKey, normalizePath } from "./router";

export function AuthenticatedApp({
  auth,
}: {
  auth: ReturnType<typeof useAuthSession>;
}) {
  const capabilities = useResource(api.capabilities);
  const todos = useResource(todoApi.count);
  useEffect(() => {
    window.addEventListener(TODO_CHANGED, todos.reload);
    window.addEventListener("focus", todos.reload);
    return () => {
      window.removeEventListener(TODO_CHANGED, todos.reload);
      window.removeEventListener("focus", todos.reload);
    };
  }, [todos.reload]);
  const [path, setPath] = useState(() => normalizePath(window.location.pathname));
  const user = auth.session?.user;

  useEffect(() => {
    const changed = () => setPath(normalizePath(window.location.pathname));
    window.addEventListener("popstate", changed);
    return () => window.removeEventListener("popstate", changed);
  }, []);

  if (!user) return null;

  const navigate = (destination: string) => {
    window.history.pushState(null, "", destination);
    setPath(normalizePath(window.location.pathname));
    window.requestAnimationFrame(() =>
      document.getElementById("page-title")?.focus(),
    );
  };
  const canReadAudit = user.permissions.includes("audit.view_auditevent");
  const items = buildNavigation({
    capabilities: capabilities.data ?? {
      can_direct_create_project: false,
      can_view_projects: false,
      can_edit_projects: false,
      manage_all_projects: false,
      manage_customers: false,
      manage_people: false,
      manage_person_links: false,
      person_id: null,
    },
    canReadAudit,
  });

  return (
    <AppShell
      title={PRODUCT_NAME}
      logoSrc="/logo.svg"
      currentLabel={path.startsWith("/todos") ? "待办中心" : findNavigationLabel(items, path)}
      headerActions={<Badge count={todos.data?.count ?? 0}><Button onClick={() => { todos.reload(); navigate("/todos"); }} aria-label={`待办${todos.data ? `，${todos.data.count} 项待处理` : ""}`}>待办</Button></Badge>}
      displayName={user.display_name}
      userMenuItems={[
        { key: "/account", label: "个人中心", icon: <UserOutlined aria-hidden /> },
        { key: "/settings", label: "我的设置", icon: <SettingOutlined aria-hidden /> },
      ]}
      items={items}
      activeKey={activeNavigationKey(path)}
      routePath={path}
      onNavigate={navigate}
      onLogout={() => void auth.logout()}
      logoutLoading={auth.loggingOut}
    >
      {auth.error && (
        <Alert
          type="error"
          showIcon
          title={auth.error}
          style={{ marginBottom: 16 }}
        />
      )}
      <Suspense fallback={<PageState state="loading" />}>
        <AppRoutes
          path={path}
          user={user}
          capabilities={capabilities.data ?? null}
          capabilitiesFailed={Boolean(capabilities.error)}
          canReadAudit={canReadAudit}
          navigate={navigate}
        />
      </Suspense>
    </AppShell>
  );
}
