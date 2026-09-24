import { Suspense, useEffect, useState } from "react";
import { Alert } from "antd";
import { AppShell, PageState } from "@enterprise-erp/ui";
import type { useAuthSession } from "../features/auth/useAuthSession";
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
  const [path, setPath] = useState(() => normalizePath(window.location.pathname));
  const user = auth.session?.user;

  useEffect(() => {
    const changed = () => setPath(normalizePath(window.location.pathname));
    window.addEventListener("popstate", changed);
    return () => window.removeEventListener("popstate", changed);
  }, []);

  if (!user) return null;

  const navigate = (destination: string) => {
    const nextPath = normalizePath(destination);
    window.history.pushState(null, "", nextPath);
    setPath(nextPath);
    window.requestAnimationFrame(() =>
      document.getElementById("page-title")?.focus(),
    );
  };
  const canReadAudit = user.permissions.includes("audit.view_auditevent");
  const canManageOrganization = user.permissions.includes(
    "organization.manage_organization",
  );
  const items = buildNavigation({
    capabilities: capabilities.data ?? {
      can_view_projects: false,
      can_edit_projects: false,
      manage_all_projects: false,
      manage_customers: false,
      manage_people: false,
      manage_person_links: false,
      person_id: null,
    },
    canReadAudit,
    canManageOrganization,
  });

  return (
    <AppShell
      title="Enterprise ERP"
      currentLabel={findNavigationLabel(items, path)}
      displayName={user.display_name}
      items={items}
      activeKey={activeNavigationKey(path)}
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
