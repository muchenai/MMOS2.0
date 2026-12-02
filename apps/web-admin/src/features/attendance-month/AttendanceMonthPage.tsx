import { PageState } from "@mmos/ui";
import { useAttendanceClockRefresh } from "../attendance-test-clock/context";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { monthApi } from "./api";
import { AttendanceMonthWorkspace } from "./AttendanceMonthWorkspace";
import { MonthChangeDetail } from "./MonthChangeDetail";

export default function AttendanceMonthPage({ path, navigate }: {
  path: string;
  navigate: (path: string) => void;
}) {
  const state = useResource(monthApi.capabilities, {
    refreshOnPermissionsChanged: true,
    preserveDataOnReload: true,
  });
  useAttendanceClockRefresh(state.reload);
  const caps = state.data;
  if (!caps) return <ResourceState error={state.error} reload={state.reload} />;

  const canOpenMonth = caps.can_read || caps.can_submit;
  if (path === "/attendance" && (canOpenMonth || caps.can_manage_scope || caps.can_view_summary || caps.can_reconcile_duplicates)) {
    return <AttendanceMonthWorkspace capabilities={caps} navigate={navigate} />;
  }
  const match = /^\/attendance\/month-changes\/([1-9]\d*)$/.exec(path);
  if (match && canOpenMonth && Number.isSafeInteger(Number(match[1]))) {
    return <MonthChangeDetail key={path} id={Number(match[1])} writable navigate={navigate} />;
  }
  return <PageState state="forbidden" />;
}
