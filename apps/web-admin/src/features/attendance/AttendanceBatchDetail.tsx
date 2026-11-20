import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  Button,
  Checkbox,
  Descriptions,
  Select,
  Space,
  Table,
  Tag,
} from "antd";
import { DetailPageHeader } from "@mmos/ui";
import { ApiError, type Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { ResourceState } from "../projects/ResourceState";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { attendanceApi } from "./api";
import { useBatchMutation } from "./useBatchMutation";
import {
  attendanceFields,
  batchRowReason,
  batchFailure,
  batchStatus,
  displayValue,
} from "./presentation";
import { AttendanceStatus } from "./AttendanceStatus";
import "./attendance.css";

export function AttendanceBatchDetail(props: Parameters<typeof BatchDetailContent>[0]) {
  return <BatchDetailContent key={props.id} {...props} />;
}

export function AttendanceBatchDetailPage({
  id,
  navigate,
}: {
  id: number;
  navigate: (path: string) => void;
}) {
  return (
    <section className="erp-workspace attendance-batch-detail-page">
      <DetailPageHeader
        title="整表批次详情"
        back={{ label: "返回整表批次", onClick: () => navigate("/attendance/batches") }}
      />
      <AttendanceBatchDetail
        id={id}
        navigate={navigate}
        onConfirmed={() => undefined}
        onDenied={() => navigate("/attendance/batches")}
      />
    </section>
  );
}

function BatchDetailContent({
  id: initialId,
  navigate,
  onConfirmed,
  onDenied,
}: {
  id: number;
  navigate: (path: string) => void;
  onConfirmed: () => void;
  onDenied: (error: Error) => void;
}) {
  const [id, setActiveId] = useState(initialId);
  const [page, setPage] = useState(1),
    [errorsOnly, setErrorsOnly] = useState(false),
    [revoked, setRevoked] = useState(false);
  const [choices, setChoices] = useState<Record<string, string>>({}),
    [dirty, setDirty] = useState(false),
    [excluded, setExcluded] = useState(false),
    [names, setNames] = useState<number[]>([]);
  const intent = useRef<Schema["AttendanceBatchConfirmInput"] | undefined>(
    undefined,
  );
  const state = useResource(
    useCallback((signal: AbortSignal) => attendanceApi.batch(id, signal), [id]),
    { refreshOnPermissionsChanged: true },
  );
  const rows = useResource(
    useCallback(
      (signal: AbortSignal) =>
        attendanceApi.batchRows(id, (page - 1) * 20, errorsOnly, signal),
      [id, page, errorsOnly],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const denyState = state.deny,
    denyRows = rows.deny;
  const deny = useCallback(
    (error: Error) => {
      setRevoked(true);
      denyState(error);
      denyRows(error);
      onDenied(error);
    },
    [denyState, denyRows, onDenied],
  );
  const mutation = useBatchMutation(deny, () => {
    setDirty(true);
    intent.current = undefined;
    state.reload();
    rows.reload();
  });
  const reload = state.reload,
    reloadRows = rows.reload;
  useEffect(() => {
    const clear = () => {
      setRevoked(true);
      intent.current = undefined;
      setChoices({});
      setNames([]);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const error = state.error || rows.error;
  const denied =
    error instanceof ApiError && [401, 403, 404].includes(error.status);
  useEffect(() => {
    let cancelled = false;
    if (!revoked && denied && error)
      queueMicrotask(() => {
        if (!cancelled) deny(error);
      });
    return () => {
      cancelled = true;
    };
  }, [error, deny, revoked, denied]);
  const waiting =
    state.data &&
    (["QUEUED", "RUNNING"].includes(state.data.read_status) ||
      state.data.status === "PENDING_REVIEW" ||
      state.data.submissions.some(
        (child) =>
          ["QUEUED", "RUNNING"].includes(child.read_status) ||
          child.approval_status === "PENDING_REVIEW",
      ));
  useEffect(() => {
    if (!waiting || revoked) return;
    const timer = window.setTimeout(() => {
      reload();
      reloadRows();
    }, 2500);
    return () => window.clearTimeout(timer);
  }, [waiting, revoked, reload, reloadRows, state.data]);
  if (revoked || denied)
    return <Alert type="warning" title="权限已变化，请关闭后重新打开批次。" />;
  if (!state.data) return <ResourceState error={state.error} reload={reload} />;
  const batch = state.data;
  const confirmed = Boolean(batch.confirmed_at);
  const blocked =
    mutation.pending ||
    dirty ||
    !batch.can_confirm ||
    (batch.error_count > 0 && !excluded) ||
    batch.projects.some(
      (project) =>
        project.name_mismatch &&
        project.project_id !== null &&
        !names.includes(project.project_id),
    );
  const invalidateIntent = () => {
    if (intent.current) setDirty(true);
    intent.current = undefined;
  };
  return (
    <Space orientation="vertical" className="attendance-batch">
      <div className="attendance-batch-summary">
        <strong>
          批次 #{batch.id} · {batch.month}
        </strong>
        <Tag color={batch.status === "COMPLETED" ? "success" : "processing"}>
          {batchStatus(batch.status)}
        </Tag>
      </div>
      <p>
        识别人数 {batch.person_count} 人；源表 {batch.row_count} 行；有效{" "}
        {batch.valid_count} 行；异常 {batch.error_count} 行。
      </p>
      {batch.status === "RESTRICTED" && (
        <Alert type="warning" title="部分项目权限受限" />
      )}
      {batch.error_code && (
        <Alert
          type="error"
          title={batchFailure(batch.error_code)}
          description="请核对来源后重新解析。"
        />
      )}
      {batch.missing_columns.length > 0 && (
        <Alert
          type="warning"
          title={`源表缺少列：${batch.missing_columns.join("、")}`}
        />
      )}
      {batch.error_count > 0 && (
        <Alert
          type="warning"
          title={
            confirmed
              ? "异常行未导入，原有效值保留。"
              : "异常行未导入。请修正源表后重新解析，或确认排除。"
          }
        />
      )}
      <Descriptions
        size="small"
        bordered
        column={{ xs: 1, sm: 2 }}
        items={[
          {
            key: "url",
            label: "来源链接",
            children: (
              <span className="attendance-batch-url">{batch.source.url}</span>
            ),
          },
          {
            key: "sheet",
            label: "来源子表",
            children: batch.source.sheet_id || "—",
          },
          {
            key: "time",
            label: "读取时间",
            children: formatDateTime(batch.source.read_at),
          },
        ]}
      />
      <Table
        size="small"
        rowKey={(project) => project.project_code}
        dataSource={batch.projects}
        pagination={false}
        scroll={{ x: 700 }}
        columns={[
          { title: "项目编号", dataIndex: "project_code" },
          {
            title: "ERP 项目",
            render: (_, project) =>
              project.project_id === null ? "项目不可用" : project.project_name,
          },
          {
            title: "源表项目名",
            render: (_, project) => project.source_project_names.join("、"),
          },
          {
            title: "人数 / 行数",
            render: (_, project) =>
              `${project.person_count} 人 / ${project.row_count} 行`,
          },
          {
            title: "有效 / 异常",
            render: (_, project) =>
              `${project.valid_count} / ${project.error_count}`,
          },
          {
            title: "名称核对",
            render: (_, project) =>
              project.name_mismatch &&
              project.project_id !== null &&
              !confirmed ? (
                <Checkbox
                  disabled={mutation.pending}
                  checked={names.includes(project.project_id)}
                  onChange={(event) => {
                    invalidateIntent();
                    setNames(
                      event.target.checked
                        ? [...names, project.project_id!]
                        : names.filter((value) => value !== project.project_id),
                    );
                  }}
                >
                  确认 {project.project_code} 名称差异
                </Checkbox>
              ) : project.name_mismatch ? (
                "名称有差异"
              ) : (
                "—"
              ),
          },
        ]}
      />
      <Checkbox
        checked={errorsOnly}
        onChange={(event) => {
          setErrorsOnly(event.target.checked);
          setPage(1);
        }}
      >
        仅显示异常行
      </Checkbox>
      {!rows.data ? (
        <ResourceState error={rows.error} reload={reloadRows} />
      ) : (
        <Table
          size="small"
          rowKey="source_row"
          dataSource={rows.data.items}
          scroll={{ x: 1350 }}
          pagination={{
            current: page,
            pageSize: 20,
            total: rows.data.count,
            showSizeChanger: false,
            onChange: setPage,
          }}
          columns={[
            { title: "源表行号", dataIndex: "source_row", width: 90 },
            { title: "项目编号", dataIndex: "project_code", width: 130 },
            { title: "工号", dataIndex: "employee_no", width: 120 },
            { title: "源表姓名", dataIndex: "source_name", width: 110 },
            {
              title: "ERP 姓名",
              render: (_, row) =>
                row.can_read ? row.name || "—" : "无读取权限",
              width: 110,
            },
            {
              title: "项目岗位",
              width: 180,
              render: (_, row) =>
                !confirmed && row.available_roles.length > 1 ? (
                  <Select
                    aria-label={`第 ${row.source_row} 行项目岗位`}
                    style={{ width: "100%" }}
                    value={
                      (choices[String(row.source_row)] ?? row.role) || undefined
                    }
                    placeholder="请选择岗位"
                    disabled={mutation.pending}
                    options={row.available_roles.map((value) => ({
                      value,
                      label: value,
                    }))}
                    onChange={(value) => {
                      intent.current = undefined;
                      setDirty(true);
                      setChoices({
                        ...choices,
                        [String(row.source_row)]: value,
                      });
                    }}
                  />
                ) : (
                  row.role || "—"
                ),
            },
            ...attendanceFields.map(([key, title]) => ({
              title,
              width: 100,
              render: (_: unknown, row: Schema["AttendanceBatchRowOut"]) =>
                row.can_read ? displayValue(row.values?.[key]) : "无读取权限",
            })),
            {
              title: "异常",
              width: 240,
              render: (_, row) =>
                row.errors.map(batchRowReason).join("；") || "—",
            },
          ]}
        />
      )}
      {!confirmed && ["SUCCEEDED", "FAILED"].includes(batch.read_status) && (
            <Button loading={mutation.pending} onClick={() => {
              void mutation.run(() => attendanceApi.previewBatch(id, { version: batch.version, refresh_source: true }), result => {
                setActiveId(result.id); setExcluded(false); setErrorsOnly(false); setChoices({}); setNames([]); setDirty(false); setPage(1); intent.current = undefined;
              });
            }}>重新读取</Button>
      )}
      {!confirmed && (batch.read_status === "SUCCEEDED" || batch.error_code === "no_valid_rows") && (
        <>
          {batch.error_count > 0 && (
            <Checkbox
              disabled={mutation.pending}
              checked={excluded}
              onChange={(event) => {
                invalidateIntent();
                setExcluded(event.target.checked);
              }}
            >
              确认排除异常行并保留原有效值
            </Checkbox>
          )}
          <p>
            预览尚未生效；源表修改后需重新解析。
          </p>
          {dirty && (
            <Alert type="info" title="选择已变化，请重新预览后确认。" />
          )}
          <Space wrap>

            <Button
              loading={mutation.pending}
              disabled={mutation.pending}
              onClick={() => {
                intent.current = undefined;
                void mutation.run(
                  () =>
                    attendanceApi.previewBatch(id, {
                      version: batch.version,
                      role_choices: choices,
                    }),
                  () => {
                    setDirty(false);
                    reload();
                    reloadRows();
                  },
                );
              }}
            >
              更新核对
            </Button>
            <Button
              aria-label="确认提交有效行"
              type="primary"
              loading={mutation.pending}
              disabled={blocked}
              onClick={() => {
                intent.current ??= {
                  version: batch.version,
                  role_choices: choices,
                  exclude_errors: excluded,
                  confirmed_name_project_ids: names,
                  idempotency_key: createIdempotencyKey(),
                };
                const body = intent.current;
                void mutation.run(
                  () => attendanceApi.confirmBatch(id, body),
                  () => {
                    reload();
                    reloadRows();
                    onConfirmed();
                  },
                );
              }}
            >
              确认提交有效行
            </Button>
          </Space>
        </>
      )}
      {mutation.error && <Alert type="error" title={mutation.error} />}
      {confirmed && (
        <Table
          size="small"
          rowKey="id"
          dataSource={batch.submissions}
          pagination={false}
          scroll={{ x: 570 }}
          locale={{ emptyText: "当前范围没有可显示的子单" }}
          columns={[
            {
              title: "项目结果",
              render: (_, child) =>
                batch.projects.find(
                  (project) => project.project_id === child.project_id,
                )?.project_name || "项目不可用",
            },
            {
              title: "时限",
              render: (_, child) => (child.late ? "逾期" : "按时"),
            },
            {
              title: "读取",
              render: (_, child) => (
                <AttendanceStatus value={child.read_status} />
              ),
            },
            {
              title: "生效 / 审核",
              render: (_, child) => (
                <AttendanceStatus value={child.approval_status} />
              ),
            },
            {
              title: "操作",
              render: (_, child) =>
                child.can_view_submission ? (
                  <Button
                    onClick={() =>
                      navigate(`/attendance/submissions/${child.id}`)
                    }
                  >
                    查看子单
                  </Button>
                ) : (
                  "无读取权限"
                ),
            },
          ]}
        />
      )}
    </Space>
  );
}
