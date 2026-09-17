import { lazy, Suspense, useEffect, useState } from "react";
import { Alert, Descriptions, Typography } from "antd";
import {
  AppShell,
  ObjectDetailPage,
  PageState,
  type NavigationItem,
} from "@enterprise-erp/ui";
import { FeishuLoginPage } from "../features/auth/FeishuLoginPage";
import { useAuthSession } from "../features/auth/useAuthSession";
import { api } from "../features/projects/api";
import { useResource } from "../features/projects/useResource";

const SecurityEventsPage = lazy(() =>
  import("../features/audit/SecurityEventsPage").then((module) => ({
    default: module.SecurityEventsPage,
  })),
);
const BusinessPages = lazy(() => import("../features/projects/BusinessPages"));
const WorkspacePage = lazy(() =>
  import("../features/system-overview/WorkspacePage").then((module) => ({
    default: module.WorkspacePage,
  })),
);
const SystemBoundaryTable = lazy(() =>
  import("../features/system-overview/SystemBoundaryTable").then((module) => ({
    default: module.SystemBoundaryTable,
  })),
);

export function App() {
  const auth = useAuthSession();
  if (auth.loading || !auth.session?.authenticated || !auth.session.user)
    return (
      <FeishuLoginPage
        loading={auth.loading}
        session={auth.session}
        error={auth.error}
        onLogin={auth.login}
        onRetry={() => void auth.refresh()}
      />
    );
  return <AuthenticatedApp key={auth.session.user.id} auth={auth} />;
}

function AuthenticatedApp({
  auth,
}: {
  auth: ReturnType<typeof useAuthSession>;
}) {
  const capabilities = useResource(api.capabilities);
  const [path, setPath] = useState(window.location.pathname);
  useEffect(() => {
    const changed = () => setPath(window.location.pathname);
    window.addEventListener("popstate", changed);
    return () => window.removeEventListener("popstate", changed);
  }, []);
  const navigate = (key: string) => {
    window.history.pushState(null, "", key);
    setPath(key);
    window.requestAnimationFrame(() =>
      document.getElementById("page-title")?.focus(),
    );
  };
  const user = auth.session?.user;
  if (auth.loading || !auth.session?.authenticated || !user)
    return (
      <FeishuLoginPage
        loading={auth.loading}
        session={auth.session}
        error={auth.error}
        onLogin={auth.login}
        onRetry={() => void auth.refresh()}
      />
    );

  const canReadAudit = user.permissions.includes("audit.view_auditevent");
  const items: NavigationItem[] = [
    { key: "/", label: "工作台" },
    ...(capabilities.data?.can_view_projects
      ? [{ key: "/projects", label: "项目管理" }]
      : []),
    ...(capabilities.data?.manage_all_projects
      ? [{ key: "/requirements", label: "需求管理" }]
      : []),
    ...(capabilities.data?.manage_customers
      ? [{ key: "/customers", label: "客户管理" }]
      : []),
    ...(capabilities.data?.manage_people
      ? [{ key: "/people", label: "人员维护" }]
      : []),
    ...(capabilities.data?.manage_person_links
      ? [{ key: "/person-links", label: "身份关联" }]
      : []),
    { key: "/account", label: "我的账号" },
    ...(canReadAudit ? [{ key: "/audit", label: "安全审计" }] : []),
    { key: "/system", label: "系统说明" },
  ];
  const activePath = path === "/login" ? "/" : path;
  let page;
  if (activePath === "/") page = <WorkspacePage />;
  else if (activePath === "/account")
    page = (
      <ObjectDetailPage
        title="我的账号"
        description="身份信息由公司人员资料和飞书认证共同确认。"
      >
        <Descriptions
          bordered
          column={1}
          items={[
            { key: "name", label: "姓名", children: user.display_name },
            { key: "employee", label: "员工编号", children: user.employee_no },
            { key: "login", label: "登录方式", children: "飞书单点登录" },
          ]}
        />
      </ObjectDetailPage>
    );
  else if (activePath === "/system")
    page = (
      <ObjectDetailPage title="系统说明">
        <Typography.Paragraph>
          为单人开发收敛的企业经营管理 ERP
        </Typography.Paragraph>
        <SystemBoundaryTable />
      </ObjectDetailPage>
    );
  else if (activePath === "/audit" && canReadAudit)
    page = <SecurityEventsPage />;
  else if (
    /^\/(projects|requirements|customers|people|person-links)(\/|$)/.test(
      activePath,
    )
  )
    page = capabilities.data ? (
      <BusinessPages
        path={activePath}
        capabilities={capabilities.data}
        navigate={navigate}
      />
    ) : (
      <PageState state={capabilities.error ? "error" : "loading"} />
    );
  else page = <PageState state="forbidden" />;
  return (
    <AppShell
      title="Enterprise ERP"
      displayName={user.display_name}
      items={items}
      activeKey={`/${activePath.split("/")[1] ?? ""}`}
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
      <Suspense fallback={<PageState state="loading" />}>{page}</Suspense>
    </AppShell>
  );
}
