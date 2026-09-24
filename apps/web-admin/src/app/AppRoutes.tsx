import { lazy, type ReactNode } from "react";
import { PageState } from "@enterprise-erp/ui";
import type { Capabilities, Schema } from "../features/projects/api";
import { AccountPage } from "./AccountPage";
import { SystemPage } from "./SystemPage";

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
const OrganizationPage = lazy(() =>
  import("../features/organization/OrganizationPage").then((module) => ({
    default: module.OrganizationPage,
  })),
);
const SyncCenterPage = lazy(() =>
  import("../features/organization/SyncCenterPage").then((module) => ({
    default: module.SyncCenterPage,
  })),
);

interface AppRoutesProps {
  path: string;
  user: Schema["SessionUser"];
  capabilities: Capabilities | null;
  capabilitiesFailed: boolean;
  canReadAudit: boolean;
  navigate: (path: string) => void;
}

export function AppRoutes({
  path,
  user,
  capabilities,
  capabilitiesFailed,
  canReadAudit,
  navigate,
}: AppRoutesProps): ReactNode {
  if (path === "/") return <WorkspacePage />;
  if (path === "/account") return <AccountPage user={user} />;
  if (path === "/system") return <SystemPage />;
  if (path === "/audit" && canReadAudit) return <SecurityEventsPage />;
  if (user.permissions.includes("organization.manage_organization")) {
    if (path === "/organization") return <OrganizationPage />;
    if (path === "/organization/sync") return <SyncCenterPage />;
  }

  const isBusinessRoute =
    path === "/available-requirements" ||
    /^\/(projects|requirements|applications|customers|people|person-links)(\/|$)/.test(
      path,
    );
  if (isBusinessRoute) {
    if (!capabilities) {
      return <PageState state={capabilitiesFailed ? "error" : "loading"} />;
    }
    return (
      <BusinessPages
        path={path}
        capabilities={capabilities}
        navigate={navigate}
      />
    );
  }
  return <PageState state="forbidden" />;
}
