import { useCallback } from "react";
import { Alert, Descriptions } from "antd";
import { ObjectDetailPage } from "@mmos/ui";
import type { Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { displayValue } from "../attendance/presentation";
import { monthApi } from "./api";
import { MonthChangeDetail } from "./MonthChangeDetail";
export function AttendanceMonthTodo({
  task,
  navigate,
  reload,
}: {
  task: Schema["AttendanceMonthTodoDetail"];
  navigate: (path: string) => void;
  reload: () => void;
}) {
  const state = useResource(
    useCallback((signal: AbortSignal) => monthApi.capabilities(signal), []),
    { refreshOnPermissionsChanged: true },
  );
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  const change = task.attendance_month_change;
  return (
    <ObjectDetailPage
      title={task.title}
      description="月度出勤人事审核 · 整个变更一次决定"
      back={{ label: "返回待办中心", onClick: () => navigate("/todos") }}
    >
      {change ? (
        <MonthChangeDetail
          id={change.id}
          writable={state.data.ready && task.can_review}
          navigate={navigate}
          onChanged={reload}
          showWorkspaceLink={false}
        />
      ) : (
        <>
          <Descriptions
            column={1}
            items={[
              {
                key: "owner",
                label: "归属 PM",
                children: displayValue(task.submitted_snapshot.owner_pm_name),
              },
              {
                key: "month",
                label: "统计月",
                children: displayValue(task.submitted_snapshot.month),
              },
              {
                key: "actor",
                label: "实际操作人",
                children: task.initiator_name,
              },
            ]}
          />
          <Alert
            type="info"
            title="无完整明细查看权限，请联系管理员。"
          />
        </>
      )}
    </ObjectDetailPage>
  );
}
