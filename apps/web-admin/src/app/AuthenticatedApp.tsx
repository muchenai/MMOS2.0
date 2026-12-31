import { canViewSettlements } from '../features/part-time-settlements/access';
import { projectPaymentPath } from '../features/part-time-settlements/paths';
import { PilotNavigationProvider } from "../shared/navigation/PilotNavigationProvider";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Alert, Badge, Button } from "antd";
import { SettingOutlined, UserOutlined } from "@ant-design/icons";
import { AppShell, PageState } from "@mmos/ui";
import { PRODUCT_NAME } from "../shared/brand";
import type { useAuthSession } from "../features/auth/useAuthSession";
import { todoApi, TODO_CHANGED } from "../features/todos/api";
import { ReminderCenter } from "../features/reminders/ReminderCenter";
import { ApiError, api } from "../features/projects/api";
import { hrApi } from "../features/hr/api";
import {
  APPROVAL_RETURN_PATH_CHANGED_EVENT,
  clearCachedApprovalDirectory,
  readCachedApprovalDirectory,
  writeCachedApprovalDirectory,
} from "../features/hr/approvalSections";
import { PERMISSION_VIEW_CHANGED_EVENT } from "../features/permissions/viewEvents";
import { SYNC_CENTER_VIEW_CHANGED_EVENT } from "../features/organization-sync/presentation";
import { canReadApprovals } from "../features/hr/permissions";
import {
  clearCachedCapabilities,
  EMPTY_CAPABILITIES,
  PERMISSIONS_CHANGED_EVENT,
  readCachedCapabilities,
  writeCachedCapabilities,
} from "../features/projects/permissions";
import { useResource } from "../features/projects/useResource";
import { buildNavigation } from "./navigation";
import { buildBreadcrumbs } from "./breadcrumbs";
import { AppRoutes } from "./AppRoutes";
import { activeNavigationKey, normalizePath } from "./router";
import { canLeavePage } from "../shared/navigationGuard";
import { canGroupFinanceApprovals } from "../features/finance-approvals/access";
import { AttendanceTestClockProvider } from "../features/attendance-test-clock/AttendanceTestClockProvider";
import { OperationsWorkbenchLoadingState } from "../features/operations/OperationsWorkbenchLoadingState";
import { AppErrorBoundary } from "../shared/components/AppErrorBoundary";
import { clearChunkReloadGuard } from "../shared/runtime/chunkRecovery";

function RouteReadyMarker({ path }: { path: string }) {
  useEffect(() => {
    clearChunkReloadGuard();
  }, [path]);
  return null;
}

export function AuthenticatedApp({
  auth,
}: {
  auth: ReturnType<typeof useAuthSession>;
}) {
  // Keep the route mounted during refresh so an object-level denial cannot retry
  // itself merely because global menu capabilities stayed unchanged.
  const capabilities = useResource(api.capabilities, { preserveDataOnReload: true });
  const todos = useResource(todoApi.count);
  useEffect(() => {
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, capabilities.reload);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, capabilities.reload);
  }, [capabilities.reload]);
  useEffect(() => {
    window.addEventListener(TODO_CHANGED, todos.reload);
    window.addEventListener("focus", todos.reload);
    return () => {
      window.removeEventListener(TODO_CHANGED, todos.reload);
      window.removeEventListener("focus", todos.reload);
    };
  }, [todos.reload]);
  const [path, setPath] = useState(() => normalizePath(window.location.pathname));
  const [locationSearch, setLocationSearch] = useState(() => window.location.search);
  const [previousLocation, setPreviousLocation] = useState<string | undefined>(undefined);
  const [, setCrumbVersion] = useState(0);
  useEffect(() => {
    const refreshBreadcrumbs = () => setCrumbVersion(value => value + 1);
    window.addEventListener(APPROVAL_RETURN_PATH_CHANGED_EVENT, refreshBreadcrumbs);
    window.addEventListener(PERMISSION_VIEW_CHANGED_EVENT, refreshBreadcrumbs);
    window.addEventListener(SYNC_CENTER_VIEW_CHANGED_EVENT, refreshBreadcrumbs);
    return () => {
      window.removeEventListener(APPROVAL_RETURN_PATH_CHANGED_EVENT, refreshBreadcrumbs);
      window.removeEventListener(PERMISSION_VIEW_CHANGED_EVENT, refreshBreadcrumbs);
      window.removeEventListener(SYNC_CENTER_VIEW_CHANGED_EVENT, refreshBreadcrumbs);
    };
  }, []);
  const currentUrl = useRef(window.location.href);
  const historyIndex = useRef<number>(window.history.state?.mmosNavigationIndex ?? 0);
  const restoringHistory = useRef(false);
  const user = auth.session?.user;
  const userId = user?.id;
  const initialCachedCapabilities = useMemo(
    () => (userId != null ? readCachedCapabilities(userId) : undefined),
    [userId],
  );
  const initialCachedApprovalDirectory = useMemo(
    () => (userId != null ? readCachedApprovalDirectory(userId) : undefined),
    [userId],
  );
  useEffect(() => {
    if (userId == null) return;
    if (capabilities.error) {
      clearCachedCapabilities(userId);
      return;
    }
    if (capabilities.data) {
      writeCachedCapabilities(userId, capabilities.data);
    }
  }, [userId, capabilities.data, capabilities.error]);
  const effectiveCapabilities = capabilities.error
    ? undefined
    : capabilities.data ?? (capabilities.loading ? initialCachedCapabilities : undefined);
  const canReadHrApprovals = canReadApprovals(effectiveCapabilities ?? EMPTY_CAPABILITIES);
  const loadApprovalDirectory = useCallback((signal: AbortSignal) =>
    canReadHrApprovals ? hrApi.approvalDefinitions(signal) : Promise.resolve(undefined), [canReadHrApprovals]);
  const approvalDirectory = useResource(loadApprovalDirectory, {
    refreshOnPermissionsChanged: true,
    preserveDataOnReload: true,
    preserveDataOnPermissionRefresh: true,
  });
  const approvalDenied =
    approvalDirectory.error instanceof ApiError &&
    [401, 403].includes(approvalDirectory.error.status);
  useEffect(() => {
    if (userId == null) return;
    if (approvalDenied || (!capabilities.loading && !capabilities.error && !canReadHrApprovals)) {
      clearCachedApprovalDirectory(userId);
      return;
    }
    if (approvalDirectory.data) {
      writeCachedApprovalDirectory(userId, approvalDirectory.data);
    }
  }, [
    userId,
    approvalDenied,
    capabilities.loading,
    capabilities.error,
    canReadHrApprovals,
    approvalDirectory.data,
  ]);
  const approvalCacheAllowed =
    !approvalDenied &&
    ((capabilities.loading && (!effectiveCapabilities || canReadHrApprovals)) ||
      (canReadHrApprovals && approvalDirectory.loading));
  const effectiveApprovalData = approvalDenied
    ? undefined
    : approvalDirectory.data ??
      (approvalCacheAllowed ? initialCachedApprovalDirectory : undefined);
  const effectiveApprovalDirectory = useMemo(
    () => ({ ...approvalDirectory, data: effectiveApprovalData }),
    [approvalDirectory, effectiveApprovalData],
  );

  useEffect(() => {
    window.history.replaceState({ ...window.history.state, mmosNavigationIndex: historyIndex.current }, "", window.location.href);
    const changed = () => {
      if (restoringHistory.current) { restoringHistory.current = false; return; }
      if (window.location.href !== currentUrl.current && !canLeavePage()) {
        const nextIndex = window.history.state?.mmosNavigationIndex;
        if (typeof nextIndex === "number" && nextIndex !== historyIndex.current) {
          restoringHistory.current = true;
          window.history.go(historyIndex.current - nextIndex);
        } else {
          window.history.pushState({ mmosNavigationIndex: historyIndex.current }, "", currentUrl.current);
        }
        return;
      }
      historyIndex.current = window.history.state?.mmosNavigationIndex ?? historyIndex.current;
      const prevUrl = new URL(currentUrl.current, window.location.origin);
      const nextPath = normalizePath(window.location.pathname);
      if (/^\/customers\/?$/.test(window.location.pathname)) {
        window.history.replaceState(window.history.state, "", nextPath + window.location.search + window.location.hash);
      }
      if (normalizePath(prevUrl.pathname) !== nextPath) {
        setPreviousLocation(normalizePath(prevUrl.pathname) + prevUrl.search);
      }
      setPath(nextPath);
      setLocationSearch(window.location.search);
      currentUrl.current = window.location.href;
    };
    changed();
    window.addEventListener("popstate", changed);
    return () => window.removeEventListener("popstate", changed);
  }, []);

  if (!user) return null;

  const navigate = (destination: string, options?: { replace?: boolean }) => {
    if (!canLeavePage()) return;
    const prevLocation = normalizePath(window.location.pathname) + window.location.search;
    const prevPath = normalizePath(window.location.pathname);
    if (options?.replace) window.history.replaceState({ ...window.history.state, mmosNavigationIndex: historyIndex.current }, "", destination);
    else window.history.pushState({ mmosNavigationIndex: ++historyIndex.current }, "", destination);
    const nextPath = normalizePath(window.location.pathname);
    if (prevPath !== nextPath) setPreviousLocation(prevLocation);
    setPath(nextPath);
    setLocationSearch(window.location.search);
    currentUrl.current = window.location.href;
    window.requestAnimationFrame(() =>
      document.getElementById("page-title")?.focus(),
    );
  };
  const canReadAudit = effectiveCapabilities?.permissions_mode === "LEGACY"
    ? user.permissions.includes("audit.view_auditevent")
    : effectiveCapabilities?.operations?.["audit.view_auditevent"] === true || effectiveCapabilities?.operations?.["audit.view_all_audit_events"] === true;
  const items = buildNavigation({
    capabilities: effectiveCapabilities ?? EMPTY_CAPABILITIES,
    canReadAudit,
    approvalDefinitions: approvalDenied ? null : effectiveApprovalData?.items,
  });
  const navigateWithSearch = (destination: string) => {
    const previousPath = window.location.pathname;
    const previousSearch = window.location.search;
    const normalizedDestination = normalizePath(destination);
    // Clicking the already-active bare sidebar/menu link keeps the current page's
    // active query filters intact instead of wiping them. /project-people stores table
    // filters in sessionStorage and uses URL query params for view/deep-link routing,
    // so clicking its sidebar link returns to the default scheduling view.
    if (
      !destination.includes("?") &&
      !destination.includes("#") &&
      normalizedDestination === normalizePath(previousPath) &&
      normalizedDestination !== "/project-people" &&
      !(normalizedDestination === "/directory-sync" && previousSearch.includes("section="))
    ) {
      return;
    }
    navigate(destination);
    // Notify the mounted page when a shortcut or menu click changes only the query.
    if (previousPath === window.location.pathname && previousSearch !== window.location.search)
      window.dispatchEvent(new PopStateEvent("popstate"));
  };

  const unifiedDirectInitiation = Boolean(
    effectiveCapabilities?.unified_initiation_enabled === true &&
    effectiveCapabilities?.operations?.["annotation.assign_application_pm"] === true,
  );

  return (
    <PilotNavigationProvider key={user.id} userId={user.id} path={path} previousLocation={previousLocation}>
    <AttendanceTestClockProvider key={user.id} enabled={path === "/system-status" || path === "/output-attendance" || /^\/attendance(?:\/|$)/.test(path)}>
    <AppShell
      title={PRODUCT_NAME}
      logoSrc="/brand/mmos-2.0-icon.svg"
      wordmarkSrc="/brand/mmos-2.0-logo.svg"
      breadcrumbs={buildBreadcrumbs(path, PRODUCT_NAME, items, window.location.search, {
        unifiedDirectInitiation,
        loading:
          (capabilities.loading && !effectiveCapabilities) ||
          (canReadHrApprovals && approvalDirectory.loading && !effectiveApprovalData),
      })}
      headerActions={(
        <>
          <Badge count={todos.data?.count ?? 0} offset={[-2, 2]}>
            <Button onClick={() => { todos.reload(); navigate("/todos"); }} aria-label={`待办${todos.data ? `，${todos.data.count} 项待处理` : ""}`}>待办</Button>
          </Badge>
          <ReminderCenter key={user.id} navigate={navigateWithSearch} locationSearch={locationSearch} />
        </>
      )}
      displayName={user.display_name}
      avatarUrl={user.avatar_url}
      userMenuItems={[
        { key: "/account", label: "个人中心", icon: <UserOutlined aria-hidden /> },
        { key: "/settings", label: "我的设置", icon: <SettingOutlined aria-hidden /> },
      ]}
      items={items}
      activeKey={activeNavigationKey(path, canGroupFinanceApprovals(effectiveCapabilities ?? EMPTY_CAPABILITIES) || (path.startsWith(projectPaymentPath) && canViewSettlements(effectiveCapabilities ?? EMPTY_CAPABILITIES)))}
      routePath={path}
      onNavigate={navigateWithSearch}
      onLogout={() => { if (canLeavePage()) void auth.logout(); }}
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
      <AppErrorBoundary resetKey={path} scope="route">
        <Suspense fallback={path === "/" || /^\/workbench(?:\/|$)/.test(path) ? <OperationsWorkbenchLoadingState /> : <PageState state="loading" />}>
          <AppRoutes
            path={path}
            user={user}
            capabilities={effectiveCapabilities ?? null}
            capabilitiesLoading={capabilities.loading && !effectiveCapabilities}
            capabilitiesFailed={Boolean(capabilities.error)}
            canReadAudit={canReadAudit}
            approvalDirectory={effectiveApprovalDirectory}
            navigate={navigate}
          />
          <RouteReadyMarker path={path} />
        </Suspense>
      </AppErrorBoundary>
    </AppShell>
    </AttendanceTestClockProvider>
    </PilotNavigationProvider>
  );
}
