import { ApprovalHistory } from "../todos/ApprovalProgress";
import { useMonthMutation as useMutation } from "./useMonthMutation";
import { useCallback, useEffect, useRef, useState } from "react";
import { DetailPageHeader, useStickyStack } from "@mmos/ui";
import {
  Alert,
  Button,
  Checkbox,
  Descriptions,
  Popconfirm,
  Space,
  Steps,
  Table,
  Tabs,
  Tag,
} from "antd";
import type { Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { useAttendanceClockRefresh } from "../attendance-test-clock/context";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { ResourceState } from "../projects/ResourceState";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { refreshTodos } from "../todos/api";
import { monthApi } from "./api";
import { AttendanceTemplateLink } from "./AttendanceTemplateLink";
import { MonthRemovalConfirmation } from "./MonthRemovalConfirmation";
import { MonthReviewActions } from "./MonthReviewActions";
import { attendanceFields, displayValue, monthChangeKind, monthReason, monthStatus, sourceFieldLabels } from "./presentation";
import "./attendance-month.css";
const changeLayers = [
  ":scope > .ant-space-item:has(> .erp-detail-header)",
  ".attendance-change-content > .ant-space-item:has(> .attendance-change-tabs)",
];

function MonthChangeStatus({ status, errorCount }: { status: string; errorCount: number }) {
  return (
    <Tag
      color={
        ["APPLIED", "APPROVED"].includes(status)
          ? "success"
          : status === "PENDING_REVIEW"
            ? "warning"
            : undefined
      }
    >
      {monthStatus(status, errorCount)}
    </Tag>
  );
}
function ChangeContent({
  change,
  writable,
  reload,
  denied,
  onCancelled,
  inWorkspace,
}: {
  change: Schema["AttendanceMonthChangeOut"];
  writable: boolean;
  reload: () => void;
  denied: (error: Error) => void;
  onCancelled: () => void;
  inWorkspace: boolean;
}) {
  const [exclude, setExclude] = useState(false),
    [validation, setValidation] = useState("");
  const [rowFilter, setRowFilter] = useState("all");
  const mutation = useMutation(denied);
  const attempt = useRef<{ content: string; key: string } | undefined>(
    undefined,
  );
  const authority = useRef(0);
  useEffect(() => {
    const changed = () => {
      authority.current++;
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, changed);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, changed);
  }, []);
  const run = (
    content: string,
    work: (key: string) => Promise<unknown>,
    after = reload,
  ) => {
    if (attempt.current?.content !== content)
      attempt.current = { content, key: createIdempotencyKey() };
    const revision = authority.current;
    void mutation.run(
      () => work(attempt.current!.key),
      () => {
        refreshTodos();
        if (revision === authority.current) after();
      },
    );
  };
  const columns = [
    { title: "源行", dataIndex: "ordinal", width: 70 },
    {
      title: "变更动作",
      width: 110,
      render: (_: unknown, row: Schema["AttendanceMonthCandidateOut"]) =>
        row.action === "REMOVE" ? (
          <Tag color="error">已确认移除</Tag>
        ) : row.expected_effective_id ? (
          "更新"
        ) : (
          "新增"
        ),
    },
    { title: "归集对象", dataIndex: "target_name", width: 180 },
    {
      title: "类型",
      dataIndex: "target_kind",
      width: 85,
      render: (value: string) => (value === "PROJECT" ? "项目" : "部门/交付线"),
    },
    { title: "工号", dataIndex: "employee_no", width: 110 },
    { title: "姓名", dataIndex: "name", width: 110 },
    ...attendanceFields.map(([field, label]) => ({
      title: label,
      width: field === "remarks" ? 220 : 125,
      render: (_: unknown, row: Schema["AttendanceMonthCandidateOut"]) =>
        row.raw_values &&
        row.errors.some((error) => error.endsWith(`:${field}`)) ? (
          <span>
            {displayValue(row.values?.[field])}
            <small className="attendance-month-original">
              原值：{displayValue(row.raw_values[field])}
            </small>
          </span>
        ) : (
          displayValue(row.values?.[field])
        ),
    })),
    {
      title: "校验结果",
      width: 250,
      render: (_: unknown, row: Schema["AttendanceMonthCandidateOut"]) =>
        row.errors.map(monthReason).join("；") || "有效",
    },
  ];
  const expandable = {
    rowExpandable: (row: Schema["AttendanceMonthCandidateOut"]) =>
      !!row.raw_values,
    expandedRowRender: (row: Schema["AttendanceMonthCandidateOut"]) => (
      <Descriptions
        size="small"
        title="原始来源记录"
        column={{ xs: 1, sm: 2, lg: 3 }}
        items={Object.entries(sourceFieldLabels).map(([field, label]) => ({
          key: field,
          label,
          children: displayValue(row.raw_values?.[field]),
        }))}
      />
    ),
  };
  const additions = change.rows.filter(
    (row) =>
      row.action !== "REMOVE" &&
      !row.expected_effective_id &&
      !row.errors.length,
  );
  const updates = change.rows.filter(
    (row) =>
      row.action !== "REMOVE" &&
      row.expected_effective_id &&
      !row.errors.length,
  );
  const errors = change.rows.filter((row) => row.errors.length > 0);
  const fullReplacement = change.kind === "ONLINE";
  const previewing = change.status === "PREVIEW";
  const duplicates = new Map<string, { target: string; employeeNo: string; lines: number[] }>();
  if (fullReplacement && (previewing || change.status === "FAILED")) {
    for (const row of errors) {
      if (!row.errors.includes("duplicate_employee")) continue;
      const key = `${row.target_kind}:${row.target_id}:${row.employee_no}`;
      const group = duplicates.get(key);
      if (group) group.lines.push(row.ordinal);
      else duplicates.set(key, { target: row.target_name, employeeNo: row.employee_no, lines: [row.ordinal] });
    }
  }
  const removed = change.rows.filter((row) => row.action === "REMOVE");
  const rowGroups: Record<string, typeof change.rows> = {
    all: change.rows,
    additions,
    updates,
    errors,
    removed,
  };
  const replacementBlocked = change.error_count > 0 || errors.length > 0 || additions.length + updates.length === 0;
  const duplicateBlocked = duplicates.size > 0;
  const headerError = ["missing_attendance_columns", "invalid_attendance_headers", "attendance_headers_not_found"].includes(change.error_code);
  const canConfirm = writable && change.can_confirm && !duplicateBlocked;
  const applied = ["APPLIED", "APPROVED"].includes(change.status);
  return (
    <Space orientation="vertical" className="attendance-change-content" style={{ width: "100%" }}>
      <ApprovalHistory objectType="attendance_month_change" objectId={change.id}/>
      {!inWorkspace && (
        <div className="attendance-change-heading">
          <h2>{previewing ? "校验与变更预览" : "提报详情"}</h2>
          <MonthChangeStatus status={change.status} errorCount={change.error_count} />
        </div>
      )}
      {change.kind === "ONLINE" &&
        ["QUEUED", "RUNNING", "PREVIEW", "APPLIED", "PENDING_REVIEW"].includes(
          change.status,
        ) &&
        !change.can_review && (
          <Steps
            size="small"
            current={
              previewing || ["QUEUED", "RUNNING"].includes(change.status)
                ? 1
                : 2
            }
            status={
              applied || change.status === "PENDING_REVIEW"
                ? "finish"
                : "process"
            }
            items={[
              { title: "填写来源" },
              { title: "校验与变更预览" },
              { title: "确认提交" },
            ]}
          />
        )}
      {applied && <Alert type="success" title="本次出勤已生效" />}
      {change.status === "PENDING_REVIEW" && (
        <Alert
          type="info"
          title="本次出勤已提交，等待人事审核"
          description={
            change.late
              ? "已逾期，审核通过后生效。"
              : "审核通过后，本次变更生效。"
          }
        />
      )}
      <Descriptions
        size="small"
        column={{ xs: 1, sm: 2, lg: 4 }}
        items={[
          { key: "owner", label: "归属 PM", children: change.owner_pm_name },
          { key: "month", label: "统计月", children: change.month },
          { key: "kind", label: "方式", children: monthChangeKind(change.kind) },
          { key: "actor", label: "实际操作人", children: change.actor_name },
          {
            key: "submitted",
            label: "提交时间",
            children: formatDateTime(change.submitted_at),
          },
          {
            key: "late",
            label: "时限",
            children: change.late ? "逾期，统一人事审核" : "按时",
          },
        ]}
      />
      {change.source_url && (
        <details className="attendance-source-details">
          <summary>查看来源链接</summary>
          <p>{change.source_url}</p>
        </details>
      )}
      {duplicateBlocked ? (
        <Alert
          type="error"
          showIcon
          title="出勤重复，整表未提交"
          description={
            <>
              <ul className="attendance-duplicate-lines">
                {Array.from(duplicates, ([key, group]) => (
                  <li key={key}>{group.target} · {group.employeeNo} · 第 {group.lines.join("、")} 行</li>
                ))}
              </ul>
              {previewing && change.can_cancel
                ? "请取消本次提报，修正飞书源表后重新提报。"
                : "请修正飞书源表后返回重新提报。"}
            </>
          }
        />
      ) : change.error_code && (
        <Alert
          type="error"
          title={headerError && change.header_error_columns.length
            ? `第 3 行 ${change.header_error_columns.join("、")} 列与模板不符`
            : monthReason(change.error_code)}
          action={headerError && <AttendanceTemplateLink />}
        />
      )}
      {["QUEUED", "RUNNING"].includes(change.status) && (
        <Alert
          type="info"
          title="正在读取，提交时间已保留。完成后请核对并确认。"
        />
      )}
      <Tabs
        className="attendance-change-tabs"
        activeKey={rowFilter}
        onChange={setRowFilter}
        items={[
          { key: "all", label: `全部 ${change.rows.length}` },
          { key: "additions", label: `新增 ${additions.length}` },
          { key: "updates", label: `更新 ${updates.length}` },
          { key: "errors", label: `异常 ${change.error_count}` },
          ...(removed.length
            ? [{ key: "removed", label: `移除 ${removed.length}` }]
            : []),
        ]}
      />
      <Table
        key={rowFilter}
        sticky={inWorkspace}
        size="small"
        rowKey="id"
        dataSource={rowGroups[rowFilter]}
        expandable={expandable}
        columns={columns}
        scroll={{ x: 1650, y: 420 }}
        pagination={{ pageSize: 20, showSizeChanger: false }}
      />
      {fullReplacement && change.missing_records.length > 0 && (
        <Table
          sticky={inWorkspace}
          size="small"
          rowKey="id"
          dataSource={change.missing_records}
          pagination={{ pageSize: 20 }}
          columns={[
            { title: `移除 ${change.missing_records.length}`, render: () => "移除" },
            { title: "姓名", dataIndex: "name" },
            { title: "归集对象", dataIndex: "target_name" },
          ]}
        />
      )}
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Space wrap className="attendance-preview-actions">
        {writable && change.can_cancel && (
          <Button
            danger
            type="text"
            loading={mutation.pending}
            disabled={mutation.pending}
            onClick={() =>
              run(
                `cancel:${change.version}`,
                (key) =>
                  monthApi.cancel(change.id, {
                    version: change.version,
                    idempotency_key: key,
                  }),
                onCancelled,
              )
            }
          >
            取消本次提报
          </Button>
        )}
        {canConfirm && (
          <Button
            disabled={mutation.pending}
            onClick={() => {
              void mutation.run(
                () => monthApi.preview(change.id, { version: change.version }),
                reload,
              );
            }}
          >
            刷新差异预览
          </Button>
        )}
      </Space>
      {fullReplacement && previewing && replacementBlocked && !duplicateBlocked && <Alert type="error" title={change.error_count > 0 || errors.length > 0 ? "请修正异常后重试" : "空表不可覆盖"} />}
      {validation && <Alert type="error" title={validation} />}
      {canConfirm && (
        <>
          {!fullReplacement && change.error_count > 0 && (
            <Checkbox
              checked={exclude}
              disabled={mutation.pending}
              onChange={(event) => {
                setExclude(event.target.checked);
                setValidation("");
              }}
            >
              保留异常行记录，仅提交有效变更
            </Checkbox>
          )}
          {fullReplacement ? (
            <>

              <Popconfirm
                title="覆盖本月完整出勤表？"
                okText="确认覆盖"
                cancelText="取消"
                disabled={replacementBlocked || mutation.pending}
                onConfirm={() => {
                  if (replacementBlocked) return;
                  const body = {
                    version: change.version,
                    preview_token: change.preview_token,
                    remove_effective_rows: change.missing_records.map(({ id, version }) => ({ id, version })),
                    exclude_errors: false,
                  };
                  run(JSON.stringify(body), (key) => monthApi.confirm(change.id, { ...body, idempotency_key: key }));
                }}
              >
                <Button type="primary" disabled={replacementBlocked || mutation.pending} loading={mutation.pending}>确认覆盖</Button>
              </Popconfirm>
            </>
          ) : <MonthRemovalConfirmation
            token={change.preview_token}
            rows={change.missing_records}
            pending={mutation.pending}
            onConfirm={(rows) => {
              if (change.error_count > 0 && !exclude) {
                setValidation("请明确确认排除异常行后再提交");
                return;
              }
              const body = {
                version: change.version,
                preview_token: change.preview_token,
                remove_effective_rows: rows,
                exclude_errors: exclude,
              };
              run(JSON.stringify(body), (key) =>
                monthApi.confirm(change.id, { ...body, idempotency_key: key }),
              );
            }}
          />}
        </>
      )}
      {writable && change.can_retry && !duplicateBlocked && (
        <Button
          disabled={mutation.pending}
          loading={mutation.pending}
          onClick={() =>
            run(`retry:${change.version}`, (key) =>
              monthApi.retry(change.id, {
                version: change.version,
                idempotency_key: key,
              }),
            )
          }
        >
          重试读取
        </Button>
      )}
      {writable && change.can_review && (
        <MonthReviewActions
          pending={mutation.pending}
          onReview={(decision, reason) =>
            run(
              JSON.stringify({ version: change.version, decision, reason }),
              (key) =>
                monthApi.review(change.id, {
                  version: change.version,
                  decision,
                  reason,
                  idempotency_key: key,
                }),
            )
          }
        />
      )}
      {change.review_reason && (
        <Alert type="info" title={`人事核对意见：${change.review_reason}`} />
      )}
    </Space>
  );
}
export function MonthChangeDetail({
  id,
  writable,
  navigate,
  onChanged,
  showWorkspaceLink = true,
}: {
  id: number;
  writable: boolean;
  navigate: (path: string) => void;
  onChanged?: () => void;
  showWorkspaceLink?: boolean;
}) {
  const state = useResource(
    useCallback((signal: AbortSignal) => monthApi.change(id, signal), [id]),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );
  useAttendanceClockRefresh(state.reload);
  const root = useRef<HTMLDivElement>(null);
  useStickyStack(root, showWorkspaceLink ? changeLayers : undefined);
  const polls = useRef(0);
  const reload = state.reload;
  useEffect(() => {
    if (
      !state.data ||
      !["QUEUED", "RUNNING"].includes(state.data.status) ||
      polls.current >= 30
    )
      return;
    const timer = window.setTimeout(() => {
      polls.current++;
      reload();
    }, 2000);
    return () => window.clearTimeout(timer);
  }, [state.data, reload]);
  return (
    <Space
      ref={root}
      orientation="vertical"
      className="attendance-month attendance-change-panel"
      style={{ width: "100%" }}
    >
      {showWorkspaceLink ? (
        <DetailPageHeader
          title={state.data?.status === "PREVIEW" ? "校验与变更预览" : "提报详情"}
          back={{ label: "返回出勤提报", onClick: () => navigate(`/attendance${window.location.search}`) }}
          status={state.data && <MonthChangeStatus status={state.data.status} errorCount={state.data.error_count} />}
          actions={<Button onClick={state.reload}>刷新</Button>}
        />
      ) : (
        <Button onClick={state.reload}>刷新</Button>
      )}
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <ChangeContent
          key={`${state.data.id}:${state.data.version}:${state.data.preview_token}`}
          change={state.data}
          writable={writable}
          reload={() => {
            state.reload();
            onChanged?.();
          }}
          denied={state.deny}
          onCancelled={() => navigate(`/attendance${window.location.search}`)}
          inWorkspace={showWorkspaceLink}
        />
      )}
    </Space>
  );
}
