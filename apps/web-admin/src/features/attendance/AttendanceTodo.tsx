import { useEffect, useState } from "react";
import { Alert, Button, Descriptions, Input, Space } from "antd";
import type { Schema } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { refreshTodos } from "../todos/api";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { attendanceApi } from "./api";
import { AttendanceRows, AttendanceSummary } from "./AttendanceDetail";
import { displayValue } from "./presentation";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { ObjectDetailPage } from "@mmos/ui";
function Review({
  task,
  reload,
  deny,
}: {
  task: Schema["AttendanceTodoDetail"];
  reload: () => void;
  deny: (error: Error) => void;
}) {
  const [reason, setReason] = useState(""),
    [validation, setValidation] = useState(""),
    [nonce, setNonce] = useState(createIdempotencyKey);
  const mutation = useMutation(deny);
  const request = task.attendance_request;
  if (!request) return null;
  const act = (decision: "APPROVE" | "RETURN") => {
    if (!task.can_review) return;
    if (decision === "RETURN" && !reason.trim()) {
      setValidation("请填写驳回原因");
      return;
    }
    void mutation.run(
      () =>
        attendanceApi.review(request.id, {
          version: request.version,
          idempotency_key: nonce,
          decision,
          reason: reason.trim(),
        }),
      () => {
        refreshTodos();
        reload();
      },
    );
  };
  return (
    <>
      <AttendanceSummary submission={request} />
      <AttendanceRows
        project={{
          code: String(request.source_snapshot.project_code || ""),
          name: String(request.source_snapshot.project_name || ""),
        }}
        submissionId={request.id}
        review
        onDenied={deny}
      />
      {task.can_review && (
        <Space orientation="vertical" style={{ width: "100%" }}>
          <label>
            处理原因
            <Input.TextArea showCount
              aria-label="出勤处理原因"
              rows={3}
              maxLength={1000}
              value={reason}
              disabled={mutation.pending}
              onChange={(event) => {
                setReason(event.target.value);
                setNonce(createIdempotencyKey());
                setValidation("");
              }}
            />
          </label>
          {(validation || mutation.error) && (
            <Alert type="error" title={validation || mutation.error?.message} />
          )}
          <Space wrap>
            <Button
              type="primary"
              loading={mutation.pending}
              disabled={mutation.pending}
              onClick={() => act("APPROVE")}
            >
              通过出勤
            </Button>
            <Button
              danger
              loading={mutation.pending}
              disabled={mutation.pending}
              onClick={() => act("RETURN")}
            >
              驳回出勤
            </Button>
          </Space>
        </Space>
      )}
    </>
  );
}
export function AttendanceTodo({
  task,
  navigate,
  reload,
  deny,
}: {
  task: Schema["AttendanceTodoDetail"];
  navigate: (path: string) => void;
  reload: () => void;
  deny: (error: Error) => void;
}) {
  const [revoked, setRevoked] = useState(false);
  useEffect(() => {
    const clear = () => setRevoked(true);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  if (revoked)
    return <Alert type="warning" title="权限已变化，正在重新检查待办。" />;
  return (
    <div className="attendance-todo"><ObjectDetailPage title={task.title} description="出勤审核 · 核对提报人员、统计月份与出勤明细" actions={<Space wrap>
        <Button onClick={() => navigate("/todos")}>返回待办中心</Button>
        {task.attendance_request?.can_view_submission && (
          <Button
            onClick={() =>
              navigate(`/attendance/submissions/${task.attendance_request?.id}`)
            }
          >
            查看项目出勤
          </Button>
        )}
      </Space>}>
      <Alert
        type="info"
        title="HR 审核只处理固定提报快照，人员、字段与提交时间不可修改。"
      />
      {task.attendance_request ? (
        <Review
          key={task.attendance_request.version}
          task={task}
          reload={reload}
          deny={deny}
        />
      ) : (
        <>
          <Descriptions
            bordered
            column={1}
            items={[
              {
                key: "month",
                label: "统计月",
                children: displayValue(task.submitted_snapshot.month),
              },
              {
                key: "project",
                label: "项目编号",
                children: displayValue(task.submitted_snapshot.project_code),
              },
              { key: "actor", label: "发起人", children: task.initiator_name },
              {
                key: "status",
                label: "状态",
                children: <EnumTag domain="todo" value={task.status} />,
              },
            ]}
          />
          <Alert
            type="info"
            title="完整提报需要出勤读取权限；当前仅展示安全的提报元数据。"
          />
        </>
      )}
    </ObjectDetailPage></div>
  );
}
