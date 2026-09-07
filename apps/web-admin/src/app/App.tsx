import { useEffect, useState } from "react";
import { Alert, Descriptions, Typography } from "antd";
import {
  AppShell,
  ObjectDetailPage,
  PageState,
  type NavigationItem,
} from "@enterprise-erp/ui";
import { FeishuLoginPage } from "../features/auth/FeishuLoginPage";
import { useAuthSession } from "../features/auth/useAuthSession";
import { WorkspacePage } from "../features/system-overview/WorkspacePage";
import { SystemBoundaryTable } from "../features/system-overview/SystemBoundaryTable";
import { SecurityEventsPage } from "../features/audit/SecurityEventsPage";

export function App() {
  const auth = useAuthSession();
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
  else page = <PageState state="forbidden" />;
  return (
    <AppShell
      title="Enterprise ERP"
      displayName={user.display_name}
      items={items}
      activeKey={activePath}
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
      {page}
    </AppShell>
  );
}
