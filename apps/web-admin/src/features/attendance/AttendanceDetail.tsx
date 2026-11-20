import { useCallback, useEffect, useRef, useState } from "react";
import { DetailPageHeader, useStickyStack } from "@mmos/ui";
import {
  Button,
  Checkbox,
  Descriptions,
  Modal,
  Space,
  Table,
} from "antd";
import type { Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { attendanceApi } from "./api";
import {
  attendanceFields,
  attendanceReason,
  displayValue,
  sourceLabel,
} from "./presentation";
import { AttendanceStatus } from "./AttendanceStatus";
import { AttendanceRowEditor } from "./AttendanceRowEditor";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { refreshTodos } from "../todos/api";
const submissionLayers = [
  ":scope > .ant-space-item:has(> .erp-detail-header)",
  ".attendance-row-filters",
];

export function AttendanceSummary({
  submission,
}: {
  submission: Schema["AttendanceSubmissionOut"];
}) {
  return (
    <Descriptions
      bordered
      size="small"
      column={2}
      items={[
        {
          key: "project",
          label: "项目",
          children: `${displayValue(submission.source_snapshot.project_code)} ${displayValue(submission.source_snapshot.project_name)}`,
        },
        { key: "month", label: "统计月", children: submission.month },
        { key: "actor", label: "提报人", children: submission.actor_name },
        {
          key: "source",
          label: "数据来源",
          children: sourceLabel(submission.source_kind),
        },
        {
          key: "submitted",
          label: "提交时间",
          children: formatDateTime(submission.submitted_at),
        },
        {
          key: "late",
          label: "时效判定",
          children: submission.late ? "逾期，需 HR 审核" : "按时提报",
        },
        {
          key: "read",
          label: "读取状态",
          children: <AttendanceStatus value={submission.read_status} />,
        },
        {
          key: "approval",
          label: "审批结果",
          children: <AttendanceStatus value={submission.approval_status} />,
        },
        {
          key: "counts",
          label: "行结果",
          children: `正常 ${submission.valid_count} 行 / 异常 ${submission.error_count} 行`,
        },
        {
          key: "headers",
          label: "缺失表头",
          children: submission.missing_columns.join("、") || "—",
        },
        {
          key: "reviewer",
          label: "审核人",
          children: submission.reviewer_name || "—",
        },
        {
          key: "reviewed",
          label: "审核时间",
          children: formatDateTime(submission.reviewed_at),
        },
        {
          key: "reason",
          label: "处理原因",
          children: submission.review_reason || "—",
        },
        {
          key: "error",
          label: "失败原因",
          children: submission.error_code
            ? attendanceReason(submission.error_code)
            : "—",
        },
        {
          key: "url",
          label: "原始来源",
          children: displayValue(submission.source_snapshot.url),
        },
      ]}
    />
  );
}
export function AttendanceRows({
  submissionId,
  review = false,
  onDenied,
  onEdit,
  project,
}: {
  submissionId: number;
  project?: { code: string; name: string };
  review?: boolean;
  onDenied: (error: Error) => void;
  onEdit?: (row: Schema["AttendanceRowOut"]) => void;
}) {
  const [page, setPage] = useState(1),
    [errorsOnly, setErrorsOnly] = useState(false);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        (review ? attendanceApi.reviewRows : attendanceApi.rows)(
          submissionId,
          (page - 1) * 20,
          errorsOnly,
          signal,
        ),
      [review, submissionId, page, errorsOnly],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useEffect(() => {
    if (state.error) onDenied(state.error);
  }, [state.error, onDenied]);
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  return (
    <>
      <div className="attendance-row-filters">
        <Checkbox
          checked={errorsOnly}
          onChange={(event) => {
            setErrorsOnly(event.target.checked);
            setPage(1);
          }}
        >
          仅看异常行
        </Checkbox>
      </div>
      <Table
        sticky={!review}
        className="oa-scroll-table"
        size="small"
        rowKey="id"
        scroll={{ x: 1650 }}
        dataSource={state.data.items}
        pagination={{
          current: page,
          total: state.data.count,
          pageSize: 20,
          showSizeChanger: false,
          onChange: setPage,
        }}
        columns={[
          {
            title: "工号",
            dataIndex: "employee_no",
            fixed: "left",
            width: 100,
            render: displayValue,
          },
          { title: "姓名", dataIndex: "name", fixed: "left", width: 110 },
          ...(project
            ? [
                {
                  title: "项目编号",
                  width: 125,
                  render: () => displayValue(project.code),
                },
                {
                  title: "项目名称",
                  width: 160,
                  render: () => displayValue(project.name),
                },
              ]
            : []),
          {
            title: "项目角色",
            dataIndex: "role",
            width: 120,
            render: displayValue,
          },
          ...attendanceFields.map(([field, label]) => ({
            title:
              field === "attendance_days"
                ? "出勤总天数"
                : field === "performance_amount"
                  ? "提成/绩效"
                  : field === "extra_amount"
                    ? "其他额外发放金额"
                    : label,
            width: field === "remarks" ? 220 : 120,
            render: (_: unknown, row: Schema["AttendanceRowOut"]) =>
              displayValue(row.values[field]),
          })),
          {
            title: "行结果",
            width: 250,
            render: (_, row) =>
              row.errors.length
                ? row.errors.map(attendanceReason).join("；")
                : row.updated
                  ? "已生效"
                  : "候选，未生效",
          },
          {
            title: "生效时间",
            dataIndex: "effective_at",
            width: 180,
            render: formatDateTime,
          },
          {
            title: "替换来源",
            width: 140,
            render: (_, row) =>
              row.replaces_id ? `替换原行 #${row.replaces_id}` : "—",
          },
          ...(onEdit
            ? [
                {
                  title: "操作",
                  width: 110,
                  render: (_: unknown, row: Schema["AttendanceRowOut"]) => (
                    <Button
                      disabled={!row.can_edit}
                      title={attendanceReason(row.edit_reason)}
                      onClick={() => onEdit(row)}
                    >
                      修改行
                    </Button>
                  ),
                },
              ]
            : []),
        ]}
      />
    </>
  );
}
export function AttendanceDetail({
  id,
  navigate,
  readOnly = false,
}: {
  id: number;
  navigate: (path: string) => void;
  readOnly?: boolean;
}) {
  const [selected, setSelected] = useState<Schema["AttendanceRowOut"]>();
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const clear = () => setSelected(undefined);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => attendanceApi.detail(id, signal),
      [id],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useStickyStack(root, state.data ? submissionLayers : undefined);
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  return (
    <Space ref={root} className="attendance-submission-detail" orientation="vertical" style={{ width: "100%" }}>
      <DetailPageHeader
        title="出勤提报详情"
        back={{ label: "返回出勤提报", onClick: () => navigate("/attendance") }}
        actions={
          <>
            <Button onClick={state.reload}>刷新状态</Button>
            <Button
              onClick={() =>
                navigate(
                  `/attendance/projects/${state.data!.project_id}/month/${state.data!.month}`,
                )
              }
            >
              项目工作台
            </Button>
          </>
        }
      />
      <AttendanceSummary submission={state.data} />
      <AttendanceRows
        key={state.data.version}
        submissionId={id}
        project={{
          code: displayValue(state.data.source_snapshot.project_code),
          name: displayValue(state.data.source_snapshot.project_name),
        }}
        onDenied={state.deny}
        onEdit={readOnly ? undefined : setSelected}
      />
      <Modal
        title="修改人员出勤"
        open={Boolean(selected)}
        onCancel={() => setSelected(undefined)}
        footer={null}
        destroyOnHidden
        width={560}
        style={{ top: 24, maxWidth: "calc(100vw - 32px)" }}
        styles={{
          body: { maxHeight: "calc(100dvh - 160px)", overflowY: "auto" },
        }}
      >
        {selected && (
          <AttendanceRowEditor
            row={selected}
            context={{
              project_code: displayValue(
                state.data.source_snapshot.project_code,
              ),
              project_name: displayValue(
                state.data.source_snapshot.project_name,
              ),
              month: state.data.month,
              pm_name: displayValue(state.data.source_snapshot.pm_name),
            }}
            onDenied={state.deny}
            onSaved={(submission) => {
              setSelected(undefined);
              refreshTodos();
              navigate(`/attendance/submissions/${submission.id}`);
            }}
          />
        )}
      </Modal>
    </Space>
  );
}
