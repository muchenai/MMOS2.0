import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Modal, Select, Space, Table, Tabs } from "antd";
import { DatePicker, useStickyStack } from "@mmos/ui";
import dayjs from "dayjs";
import type { Schema } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { refreshTodos } from "../todos/api";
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
import { AttendanceSummary } from "./AttendanceDetail";
import { useRevisionReload } from "./useRevisionReload";
import { useAttendanceClockRefresh } from "../attendance-test-clock/context";

/** What the page header needs to prefill or explain the single submit entry. */
export type ProjectContext = {
  projectId: number;
  projectName: string;
  label: string;
  month: string;
  canSubmit: boolean;
  editable: boolean;
};
const projectMonthLayers = [
  ":scope > .attendance-toolbar",
  ":scope > .ant-tabs > .ant-tabs-nav",
];
const PAGE = 20;

function Effective({
  projectId,
  month,
  navigate,
  onEdit,
  onDenied,
}: {
  projectId: number;
  month: string;
  navigate: (path: string) => void;
  onEdit: (row: Schema["AttendanceEffectiveRow"]) => void;
  onDenied: (error: Error) => void;
}) {
  const [page, setPage] = useState(1);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        attendanceApi.effective(projectId, month, (page - 1) * PAGE, signal),
      [projectId, month, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useEffect(() => {
    if (state.error) onDenied(state.error);
  }, [state.error, onDenied]);
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  return (
    <Table
      sticky
      className="oa-scroll-table"
      size="small"
      rowKey="id"
      scroll={{ x: 1700 }}
      dataSource={state.data.items}
      locale={{ emptyText: "本月暂无有效出勤；待审批行在提报记录中查看。" }}
      pagination={{
        current: page,
        pageSize: PAGE,
        total: state.data.count,
        showSizeChanger: false,
        onChange: setPage,
      }}
      columns={[
        {
          title: "工号",
          dataIndex: "employee_no",
          fixed: "left",
          width: 190,
          onCell: () => ({ style: { whiteSpace: "nowrap" } }),
          render: displayValue,
        },
        { title: "姓名", dataIndex: "name", fixed: "left", width: 100 },
        { title: "项目角色", dataIndex: "role", width: 110 },
        ...attendanceFields.map(([field, label]) => ({
          title: label,
          width: field === "remarks" ? 180 : 110,
          render: (_: unknown, row: Schema["AttendanceEffectiveRow"]) =>
            displayValue(row.values[field]),
        })),
        {
          title: "来源",
          dataIndex: "source_kind",
          width: 120,
          render: sourceLabel,
        },
        { title: "提报人", dataIndex: "actor_name", width: 100 },
        {
          title: "提交时间",
          dataIndex: "submitted_at",
          width: 180,
          render: formatDateTime,
        },
        {
          title: "生效时间",
          dataIndex: "effective_at",
          width: 180,
          render: formatDateTime,
        },
        {
          title: "操作",
          fixed: "right",
          width: 170,
          render: (_, row) => (
            <Space size={0}>
              <Button
                type="link"
                size="small"
                disabled={!row.can_edit}
                title={attendanceReason(row.edit_reason)}
                onClick={() => onEdit(row)}
              >
                修改
              </Button>
              <Button
                type="link"
                size="small"
                onClick={() =>
                  navigate(`/attendance/submissions/${row.submission_id}`)
                }
              >
                来源提报
              </Button>
            </Space>
          ),
        },
      ]}
    />
  );
}
function History({
  projectId,
  month,
  navigate,
  onDenied,
}: {
  projectId: number;
  month: string;
  navigate: (path: string) => void;
  onDenied: (error: Error) => void;
}) {
  const [page, setPage] = useState(1);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        attendanceApi.history(projectId, month, (page - 1) * PAGE, signal),
      [projectId, month, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useEffect(() => {
    if (state.error) onDenied(state.error);
  }, [state.error, onDenied]);
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  return (
    <Table
      sticky
      size="small"
      rowKey="id"
      scroll={{ x: 1000 }}
      dataSource={state.data.items}
      pagination={{
        current: page,
        pageSize: PAGE,
        total: state.data.count,
        showSizeChanger: false,
        onChange: setPage,
      }}
      columns={[
        {
          title: "提交时间",
          dataIndex: "submitted_at",
          render: formatDateTime,
        },
        { title: "来源", dataIndex: "source_kind", render: sourceLabel },
        { title: "提报人", dataIndex: "actor_name" },
        {
          title: "读取结果",
          dataIndex: "read_status",
          render: (value) => <AttendanceStatus value={value} />,
        },
        {
          title: "审批结果",
          dataIndex: "approval_status",
          render: (value) => <AttendanceStatus value={value} />,
        },
        {
          title: "正常 / 异常",
          render: (_, row) => `${row.valid_count} / ${row.error_count}`,
        },
        {
          title: "操作",
          render: (_, row) => (
            <Button
              type="link"
              size="small"
              onClick={() => navigate(`/attendance/submissions/${row.id}`)}
            >
              查看详情
            </Button>
          ),
        },
      ]}
    />
  );
}
function ProjectMonth({
  projectId,
  month,
  editableMonth,
  revision: outerRevision,
  navigate,
  onContext,
}: {
  projectId: number;
  month: string;
  editableMonth: boolean;
  revision: number;
  navigate: (path: string) => void;
  onContext: (value?: ProjectContext) => void;
}) {
  const [selected, setSelected] = useState<Schema["AttendanceEffectiveRow"]>(),
    [result, setResult] = useState<Schema["AttendanceSubmissionOut"]>(),
    [revision, setRevision] = useState(0);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => attendanceApi.roster(projectId, month, signal),
      [projectId, month],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useRevisionReload(outerRevision, state.reload);
  useEffect(() => {
    const clear = () => {
      setSelected(undefined);
      setResult(undefined);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const roster = state.data;
  useEffect(() => {
    onContext(
      roster && {
        projectId,
        projectName: roster.project_name,
        month,
        label: `${roster.project_code} ${roster.project_name}`,
        canSubmit: roster.can_submit,
        editable: editableMonth,
      },
    );
  }, [roster, projectId, month, editableMonth, onContext]);
  useEffect(() => () => onContext(undefined), [onContext]);
  const denyResource = state.deny;
  const deny = useCallback(
    (error: Error) => {
      setSelected(undefined);
      setResult(undefined);
      denyResource(error);
    },
    [denyResource],
  );
  const saved = (submission: Schema["AttendanceSubmissionOut"]) => {
    setResult(submission);
    refreshTodos();
    setRevision((value) => value + 1);
    if (submission.read_status !== "FAILED") setSelected(undefined);
  };
  if (!roster)
    return <ResourceState error={state.error} reload={state.reload} />;
  return (
    <>
      <p className="attendance-project-info">
        {roster.project_code} · {roster.project_name} · PM{" "}
        {roster.pm_name || "—"} · PA {roster.pa_name || "—"}
      </p>
      {!editableMonth && (
        <Alert type="info" title="仅本月和上月可提报，历史月份只读。" />
      )}
      {result && (
        <>
          <Alert
            type={result.read_status === "FAILED" ? "error" : "info"}
            title={
              result.read_status === "FAILED"
                ? "本次未有有效行，请保留输入并修正后再次提报。"
                : result.approval_status === "PENDING_REVIEW"
                  ? "本次提交需要 HR 审核，候选行尚未生效。"
                  : result.read_status === "QUEUED" ||
                      result.read_status === "RUNNING"
                    ? "已受理，等待在线读取；请稍后点击刷新查看结果。"
                    : `已读取：正常 ${result.valid_count} 行，异常 ${result.error_count} 行；异常行保留原值。`
            }
            action={
              roster.can_read && (
                <Button
                  type="link"
                  size="small"
                  onClick={() =>
                    navigate(`/attendance/submissions/${result.id}`)
                  }
                >
                  查看详情
                </Button>
              )
            }
          />
          <AttendanceSummary submission={result} />
        </>
      )}
      {roster.can_read ? (
        <Tabs
          key={`${revision}-${outerRevision}`}
          destroyOnHidden
          items={[
            {
              key: "effective",
              label: "当前有效数据",
              children: (
                <Effective
                  key={`${projectId}-${month}`}
                  projectId={projectId}
                  month={month}
                  navigate={navigate}
                  onEdit={setSelected}
                  onDenied={deny}
                />
              ),
            },
            {
              key: "history",
              label: "提报记录",
              children: (
                <History
                  key={`${projectId}-${month}`}
                  projectId={projectId}
                  month={month}
                  navigate={navigate}
                  onDenied={deny}
                />
              ),
            },
          ]}
        />
      ) : (
        <Alert type="info" title="无数据查看权限，请联系管理员。" />
      )}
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
              project_code: roster.project_code,
              project_name: roster.project_name,
              month: roster.month,
              pm_name: roster.pm_name,
            }}
            onSaved={saved}
            onDenied={deny}
          />
        )}
      </Modal>
    </>
  );
}

/** The 项目出勤 tab: one project and month at a time. Submitting lives in the page header. */
export function AttendanceProjectPane({
  navigate,
  initialProjectId,
  initialMonth = "",
  revision,
  onContext,
}: {
  navigate: (path: string) => void;
  initialProjectId?: number;
  initialMonth?: string;
  revision: number;
  onContext: (value?: ProjectContext) => void;
}) {
  const [search, setSearch] = useState(""),
    [offset, setOffset] = useState(0),
    [projectId, setProjectId] = useState<number | undefined>(initialProjectId),
    [picked, setPicked] = useState<{ value: number; label: string }>(),
    [chosenMonth, setChosenMonth] = useState(initialMonth);
  const caps = useResource(
    useCallback(
      (signal: AbortSignal) => attendanceApi.capabilities(signal),
      [],
    ),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );
  useAttendanceClockRefresh(caps.reload);
  const projects = useResource(
    useCallback(
      (signal: AbortSignal) => attendanceApi.projects(search, offset, signal),
      [search, offset],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const report = useCallback(
    (value?: ProjectContext) => {
      if (value) setPicked({ value: value.projectId, label: value.label });
      onContext(value);
    },
    [onContext],
  );
  const root = useRef<HTMLDivElement>(null);
  useStickyStack(
    root,
    caps.data && projects.data ? projectMonthLayers : undefined,
  );
  const firstProject = projects.data?.items[0]?.project_id;
  // Default once to the first accessible project; later searches never move the selection.
  if (projectId === undefined && !search && firstProject)
    setProjectId(firstProject);
  if (!caps.data)
    return <ResourceState error={caps.error} reload={caps.reload} />;
  if (!projects.data)
    return <ResourceState error={projects.error} reload={projects.reload} />;
  const month = chosenMonth || caps.data.selectable_months[0] || "";
  const options = projects.data.items.map((item) => ({
    value: item.project_id,
    label: `${item.project_code} ${item.project_name}`,
  }));
  if (picked && !options.some((option) => option.value === picked.value))
    options.unshift(picked);
  const count = projects.data.count;
  return (
    <div ref={root} className="attendance-project-pane">
      <div className="attendance-toolbar">
        <label>
          项目
          <Select
            aria-label="出勤项目"
            showSearch
            filterOption={false}
            placeholder="搜索项目编号或名称"
            style={{ width: 320 }}
            value={projectId}
            loading={projects.loading}
            options={options}
            notFoundContent="没有匹配的项目"
            onSearch={(value) => {
              setSearch(value);
              setOffset(0);
            }}
            popupRender={(menu) => (
              <>
                {menu}
                {count > PAGE && (
                  <Space className="attendance-select-pager">
                    <Button
                      size="small"
                      disabled={projects.loading || offset === 0}
                      onClick={() => setOffset(Math.max(0, offset - PAGE))}
                    >
                      上一页
                    </Button>
                    <Button
                      size="small"
                      disabled={projects.loading || offset + PAGE >= count}
                      onClick={() => setOffset(offset + PAGE)}
                    >
                      下一页
                    </Button>
                  </Space>
                )}
              </>
            )}
            onChange={(value: number) => {
              setPicked(options.find((option) => option.value === value));
              setProjectId(value);
            }}
          />
        </label>
        <label>
          统计月
          <DatePicker
            aria-label="统计月"
            picker="month"
            format="YYYY-MM"
            allowClear={false}
            value={month ? dayjs(month) : null}
            onChange={(value) => {
              if (value) setChosenMonth(value.format("YYYY-MM"));
            }}
          />
        </label>
      </div>
      {projectId && month ? (
        <ProjectMonth
          key={`${projectId}-${month}`}
          projectId={projectId}
          month={month}
          editableMonth={caps.data.selectable_months.includes(month)}
          revision={revision}
          navigate={navigate}
          onContext={report}
        />
      ) : (
        <Alert type="info" title="暂无可访问项目，请联系管理员。" />
      )}
    </div>
  );
}
