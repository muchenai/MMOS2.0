import { lazy, type ReactNode } from "react";
import { PageState } from "@mmos/ui";
import type { Capabilities, Schema } from "../features/projects/api";
import { AccountPage } from "./AccountPage";
import { SystemPage } from "./SystemPage";
import { PersonalSettingsPage } from "./PersonalSettingsPage";
import BusinessPages from "../features/projects/BusinessPages";
import { RequirementsListLoading } from "../features/projects/RequirementListLoading";
import { hasBusinessAccess } from "../features/projects/permissions";
import { requirementSection } from "../features/projects/requirementSections";

const SecurityEventsPage = lazy(() =>
  import("../features/audit/SecurityEventsPage").then((module) => ({
    default: module.SecurityEventsPage,
  })),
);
const OutputPage = lazy(() => import("../features/output/OutputPage"));
const ProjectGroupSettings = lazy(() => import('../features/project-groups/ProjectGroupSettings'));
const AttendancePage = lazy(() => import('../features/attendance/AttendancePage'));
const TodoPage = lazy(() => import("../features/todos/TodoPage"));
const QuotationPage = lazy(() => import("../features/quotations/QuotationPage"));
const PermissionManagementPage = lazy(() => import("../features/permissions/PermissionManagementPage").then((module) => ({ default: module.PermissionManagementPage })));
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
  navigate: (path: string, options?: { replace?: boolean }) => void;
}

export function AppRoutes({
  path,
  user,
  capabilities,
  capabilitiesFailed,
  canReadAudit,
  navigate,
}: AppRoutesProps): ReactNode {
  if (/^\/todos(?:\/|$)/.test(path)) return <TodoPage path={path} navigate={navigate} canViewOutputTasks={Boolean(capabilities && (hasBusinessAccess(capabilities, "annotation.view_project_output") || hasBusinessAccess(capabilities, "annotation.sync_project_output")))} />;
  if (path === "/") return <WorkspacePage />;
  if (path === '/project-group-settings') {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    return <ProjectGroupSettings capabilities={capabilities} />;
  }
  if (/^\/attendance(?:\/|$)/.test(path)) {
    if (!capabilities) return <PageState state={capabilitiesFailed ? 'error' : 'loading'} />;
    return <AttendancePage path={path} navigate={navigate} capabilities={capabilities} />;
  }
  if (path === "/account") return <AccountPage user={user} />;
  if (path === "/settings") return <PersonalSettingsPage />;
  if (path === "/system") return <SystemPage />;
  if (path === "/audit" && canReadAudit) return <SecurityEventsPage />;
  if (/^\/quotations(?:\/|$)/.test(path)) {
    if (!capabilities) return <PageState state={capabilitiesFailed ? "error" : "loading"} />;
    return (capabilities.permissions_mode === "LEGACY" ? capabilities.can_view_projects : capabilities.operations?.["annotation.view_quotation"]) ? <QuotationPage path={path} navigate={navigate} /> : <PageState state="forbidden" />;
  }
  if (/^\/outputs(?:\/|$)/.test(path)) {
    if (!capabilities) return <PageState state={capabilitiesFailed ? "error" : "loading"} />;
    return (hasBusinessAccess(capabilities, "annotation.view_project_output_configuration") || hasBusinessAccess(capabilities, "annotation.manage_project_output_configuration") || hasBusinessAccess(capabilities, "annotation.view_project_output") || hasBusinessAccess(capabilities, "annotation.sync_project_output")) ? <OutputPage path={path} navigate={navigate} capabilities={capabilities} /> : <PageState state="forbidden" />;
  }
  if (path === "/permissions") {
    if (!capabilities) return <PageState state={capabilitiesFailed ? "error" : "loading"} />;
    return capabilities.view_permission_management
      ? <PermissionManagementPage canManage={Boolean(capabilities.manage_permission_management)} permissionsMode={capabilities.permissions_mode} />
      : <PageState state="forbidden" />;
  }

  const isBusinessRoute = path === "/finance/customers" ||
    /^\/(projects|requirements|applications|trials|quotations|acceptances|invoices|receipts|customers|people|hr-approvals|personnel-changes|organization|directory-sync)(\/|$)/.test(
      path,
    );
  if (isBusinessRoute) {
    if (!capabilities) {
      const section = requirementSection(path);
      if (section && !capabilitiesFailed) return <RequirementsListLoading fixedStatus={section.status} />;
      return <PageState state={capabilitiesFailed ? "error" : "loading"} />;
    }
    return (
      <BusinessPages
        path={path}
        capabilities={capabilities}
        navigate={navigate}
        userId={user.id}
      />
    );
  }
  return <PageState state="forbidden" />;
}
