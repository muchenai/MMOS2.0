import { useMonthMutation as useMutation } from "./useMonthMutation";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  Button,
  Checkbox,
  Descriptions,
  Space,
  Table,
  Tabs,
  Tag,
} from "antd";
import type { Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { ResourceState } from "../projects/ResourceState";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { attendanceFields, displayValue } from "../attendance/presentation";
import { refreshTodos } from "../todos/api";
import { monthApi } from "./api";
import { MonthRemovalConfirmation } from "./MonthRemovalConfirmation";
import { MonthReviewActions } from "./MonthReviewActions";
import { monthReason, monthStatus, sourceFieldLabels } from "./presentation";
function ChangeContent({
  change,
  writable,
  reload,
  denied,
  onCancelled,
}: {
  change: Schema["AttendanceMonthChangeOut"];
  writable: boolean;
  reload: () => void;
  denied: (error: Error) => void;
  onCancelled: () => void;
}) {
  const [exclude, setExclude] = useState(false),
    [validation, setValidation] = useState("");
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
    {
      title: "原有效版本",
      dataIndex: "expected_effective_version",
      width: 100,
      render: displayValue,
    },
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
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Descriptions
        size="small"
        column={{ xs: 1, sm: 2, lg: 4 }}
        items={[
          { key: "owner", label: "归属 PM", children: change.owner_pm_name },
          { key: "month", label: "统计月", children: change.month },
          { key: "actor", label: "实际操作人", children: change.actor_name },
          {
            key: "status",
            label: "处理状态",
            children: <Tag>{monthStatus(change.status)}</Tag>,
          },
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
          { key: "version", label: "提交版本", children: change.version },
          {
            key: "count",
            label: "明细",
            children: `有效 ${change.valid_count} / 异常 ${change.error_count}`,
          },
        ]}
      />
      {change.source_url && (
        <p className="attendance-batch-url">来源：{change.source_url}</p>
      )}
      {change.error_code && (
        <Alert type="error" title={monthReason(change.error_code)} />
      )}
      {["QUEUED", "RUNNING"].includes(change.status) && (
        <Alert
          type="info"
          title="出勤表正在读取，初始提交时间已保留。读取完成后请核对并确认。"
        />
      )}
      <Tabs
        items={[
          {
            key: "all",
            label: "本次明细",
            children: (
              <Table
                size="small"
                rowKey="id"
                dataSource={change.rows}
                expandable={expandable}
                columns={columns}
                scroll={{ x: 1650 }}
                pagination={{ pageSize: 20, showSizeChanger: false }}
              />
            ),
          },
          {
            key: "errors",
            label: `异常 ${change.error_count}`,
            children: (
              <Table
                size="small"
                rowKey="id"
                dataSource={change.rows.filter((row) => row.errors.length > 0)}
                expandable={expandable}
                columns={columns}
                scroll={{ x: 1650 }}
                pagination={{ pageSize: 20, showSizeChanger: false }}
              />
            ),
          },
        ]}
      />
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      {writable && change.can_cancel && (
        <Button
          danger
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
      {validation && <Alert type="error" title={validation} />}
      {writable && change.can_confirm && (
        <>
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
          {change.error_count > 0 && (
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
          <MonthRemovalConfirmation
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
          />
        </>
      )}
      {writable && change.can_retry && (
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
    { refreshOnPermissionsChanged: true },
  );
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
      orientation="vertical"
      className="attendance-month"
      style={{ width: "100%" }}
    >
      <Space>
        {showWorkspaceLink && (
          <Button onClick={() => navigate("/attendance")}>
            返回 PM 月度表
          </Button>
        )}
        <Button onClick={state.reload}>刷新变更</Button>
      </Space>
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
          onCancelled={() => navigate("/attendance")}
        />
      )}
    </Space>
  );
}
