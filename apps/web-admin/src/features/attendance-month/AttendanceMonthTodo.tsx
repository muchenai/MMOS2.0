import { useCallback } from "react";
import { Alert, Button, Descriptions, Space } from "antd";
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
      actions={
        <Space>
          <Button onClick={() => navigate("/todos")}>返回待办中心</Button>
        </Space>
      }
    >
      <Alert
        type="info"
        title="按提交快照审核新增、修改与已确认移除。审批前保持原有效数据，业务字段和提交时间不可编辑。"
      />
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
            title="当前无整个变更所需读取范围，仅展示安全提报信息。"
          />
        </>
      )}
    </ObjectDetailPage>
  );
}
