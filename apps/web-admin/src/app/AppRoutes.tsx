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

  const isBusinessRoute =
    path === "/available-requirements" ||
    path === "/trials" ||
    path === "/todos" ||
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
