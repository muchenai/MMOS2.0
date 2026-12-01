import { useCallback, useState } from "react";
import { Alert } from "antd";
import { DetailPageHeader, PageState } from "@mmos/ui";
import type { Capabilities } from "../projects/api";
import { hasBusinessAccess } from "../projects/permissions";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { AttendanceWorkspace, HistoryList } from "./AttendanceWorkspace";
import { isLegacyWorkspacePath } from "./paths";
import { monthApi } from "../attendance-month/api";
import { AttendanceMonthWorkspace } from "../attendance-month/AttendanceMonthWorkspace";
import { MonthChangeDetail } from "../attendance-month/MonthChangeDetail";
import { AttendanceDetail } from "./AttendanceDetail";
import { AttendanceBatchListPage } from "./AttendanceBatchHistory";
import { AttendanceBatchDetailPage } from "./AttendanceBatchDetail";
import "./attendance.css";
import { useAttendanceClockRefresh } from "../attendance-test-clock/context";
export function LegacyAttendancePage({
  path = "/attendance",
  navigate = () => {},
  capabilities,
}: {
  path?: string;
  navigate?: (path: string) => void;
  capabilities: Capabilities;
}) {
  const canRead = hasBusinessAccess(
      capabilities,
      "annotation.view_monthly_attendance",
    ),
    canSubmit = hasBusinessAccess(
      capabilities,
      "annotation.submit_monthly_attendance",
    );
  if (!canRead && !canSubmit) return <PageState state="forbidden" />;
  const detail = /^\/attendance\/submissions\/(\d+)$/.exec(path);
  if (detail)
    return canRead ? (
      <AttendanceDetail key={path} id={Number(detail[1])} navigate={navigate} />
    ) : (
      <PageState state="forbidden" />
    );
  const batchDetail = /^\/attendance\/batches\/(\d+)$/.exec(path);
  if (batchDetail)
    return canRead || canSubmit ? (
      <AttendanceBatchDetailPage
        key={path}
        id={Number(batchDetail[1])}
        navigate={navigate}
      />
    ) : (
      <PageState state="forbidden" />
    );
  // Records, projects and batches share one shell so switching tabs keeps its state.
  return isLegacyWorkspacePath(path) ? (
    <AttendanceWorkspace
      path={path}
      capabilities={capabilities}
      navigate={navigate}
    />
  ) : (
    <PageState state="forbidden" />
  );
}

export default function AttendancePage({
  path = "/attendance",
  navigate = () => {},
  capabilities,
}: {
  path?: string;
  navigate?: (path: string) => void;
  capabilities: Capabilities;
}) {
  const state = useResource(
    useCallback((signal: AbortSignal) => monthApi.capabilities(signal), []),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );
  useAttendanceClockRefresh(state.reload);
  const [tab, setTab] = useState("month");
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  const caps = state.data;
  if (!caps.enabled)
    return (
      <LegacyAttendancePage
        path={path}
        navigate={navigate}
        capabilities={capabilities}
      />
    );
  if (
    ![
      caps.can_read,
      caps.can_submit,
      caps.can_manage_scope,
      caps.can_view_summary,
      caps.can_reconcile_duplicates,
    ].some(Boolean)
  )
    return <PageState state="forbidden" />;
  const change = /^\/attendance\/month-changes\/(\d+)$/.exec(path);
  if (change)
    return (
      <>
        {!caps.ready && (
          <Alert type="warning" title="迁移预检未完成，当前只读。" />
        )}
        <MonthChangeDetail
          key={path}
          id={Number(change[1])}
          writable={caps.ready}
          navigate={navigate}
        />
      </>
    );
  const detail = /^\/attendance\/submissions\/(\d+)$/.exec(path);
  if (detail)
    return caps.can_read ? (
      <>
        <Alert type="info" title="历史提报只读；新提报请用 PM 月度出勤。" />
        <AttendanceDetail
          key={path}
          id={Number(detail[1])}
          navigate={navigate}
          readOnly
        />
      </>
    ) : (
      <PageState state="forbidden" />
    );
  const batchDetail = /^\/attendance\/batches\/(\d+)$/.exec(path);
  if (batchDetail)
    return caps.can_read || caps.can_submit ? (
      <AttendanceBatchDetailPage
        key={path}
        id={Number(batchDetail[1])}
        navigate={navigate}
      />
    ) : (
      <PageState state="forbidden" />
    );
  if (path === "/attendance/batches")
    return caps.can_read || caps.can_submit ? (
      <>
        {/* The workspace section owns the page title on list paths. */}
        <DetailPageHeader
          headingLevel={2}
          title="整表导入批次"
          back={{
            label: "返回出勤提报",
            onClick: () => navigate("/attendance"),
          }}
        />
        <AttendanceBatchListPage navigate={navigate} embedded />
      </>
    ) : (
      <PageState state="forbidden" />
    );
  const legacyPath = path !== "/attendance";
  const selected = legacyPath ? "legacy" : tab;
  return (
    <>
      {selected === "legacy" && caps.can_read ? (
        <>
          <DetailPageHeader
            headingLevel={2}
            title="旧版提报记录"
            back={{ label: "返回出勤提报", onClick: () => {
              setTab("month");
              if (legacyPath) navigate("/attendance");
            } }}
          />
          <Alert
            type="info"
            title="历史提报只读。"
          />
          <HistoryList navigate={navigate} revision={0} />
        </>
      ) : (
        <AttendanceMonthWorkspace
          capabilities={caps}
          navigate={navigate}
          onLegacy={() => setTab("legacy")}
        />
      )}
    </>
  );
}

