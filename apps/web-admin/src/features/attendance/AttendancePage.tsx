import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Card, Input, Modal, Space, Table, Tabs } from "antd";
import { DetailPageHeader, PageState, useStickyStack } from "@mmos/ui";
import type { Capabilities, Schema } from "../projects/api";
import {
  hasBusinessAccess,
  PERMISSIONS_CHANGED_EVENT,
} from "../projects/permissions";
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
import { AttendanceWorkspace, HistoryList } from "./AttendanceWorkspace";
import { monthApi } from "../attendance-month/api";
import { AttendanceMonthWorkspace } from "../attendance-month/AttendanceMonthWorkspace";
import { MonthChangeDetail } from "../attendance-month/MonthChangeDetail";
import { AttendanceStatus } from "./AttendanceStatus";
import { AttendanceSubmit } from "./AttendanceSubmit";
import { AttendanceRowEditor } from "./AttendanceRowEditor";
import { AttendanceDetail, AttendanceSummary } from "./AttendanceDetail";
import { AttendanceBatchListPage } from "./AttendanceBatchHistory";
import { AttendanceBatchDetailPage } from "./AttendanceBatchDetail";
import "./attendance.css";
import { useAttendanceClockRefresh } from "../attendance-test-clock/context";
const projectMonthLayers = [
  ":scope > .ant-card-body > .attendance-toolbar",
  ":scope > .ant-card-body > .ant-tabs > .ant-tabs-nav",
];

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
        attendanceApi.effective(projectId, month, (page - 1) * 20, signal),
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
        pageSize: 20,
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
          width: 180,
          render: (_, row) => (
            <Space>
              <Button
                size="small"
                disabled={!row.can_edit}
                title={attendanceReason(row.edit_reason)}
                onClick={() => onEdit(row)}
              >
                修改
              </Button>
              <Button
                size="small"
                onClick={() =>
                  navigate(`/attendance/submissions/${row.submission_id}`)
                }
              >
                历史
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
        attendanceApi.history(projectId, month, (page - 1) * 20, signal),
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
        pageSize: 20,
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
              onClick={() => navigate(`/attendance/submissions/${row.id}`)}
            >
              查看提报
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
  navigate,
}: {
  projectId: number;
  month: string;
  editableMonth: boolean;
  navigate: (path: string) => void;
}) {
  const [open, setOpen] = useState(false),
    [selected, setSelected] = useState<Schema["AttendanceEffectiveRow"]>(),
    [result, setResult] = useState<Schema["AttendanceSubmissionOut"]>(),
    [revision, setRevision] = useState(0);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => attendanceApi.roster(projectId, month, signal),
      [projectId, month],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useEffect(() => {
    const clear = () => {
      setOpen(false);
      setSelected(undefined);
      setResult(undefined);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const denyResource = state.deny;
  const deny = useCallback(
    (error: Error) => {
      setOpen(false);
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
    if (submission.read_status !== "FAILED") {
      setOpen(false);
      setSelected(undefined);
    }
  };
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  const roster = state.data;
  return (
    <>
      <Space wrap style={{ marginBottom: 12 }}>
        <span>
          {roster.project_code} · {roster.project_name} · PM{" "}
          {roster.pm_name || "—"} · PA {roster.pa_name || "—"}
        </span>
        <Button
          type="primary"
          disabled={!roster.can_submit || !editableMonth}
          onClick={() => {
            setResult(undefined);
            setOpen(true);
          }}
        >
          提报出勤
        </Button>
        <Button
          onClick={() => {
            setRevision((value) => value + 1);
            state.reload();
          }}
        >
          刷新数据
        </Button>
      </Space>
      {!editableMonth && (
        <Alert
          type="info"
          title="仅本月和上月可提报，历史月份只读。"
        />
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
                    ? "已受理，等待在线读取；请刷新状态查看结果。"
                    : `已读取：正常 ${result.valid_count} 行，异常 ${result.error_count} 行；异常行保留原值。`
            }
          />
          <AttendanceSummary submission={result} />
          {roster.can_read && (
            <Button
              onClick={() => navigate(`/attendance/submissions/${result.id}`)}
            >
              查看本次提报
            </Button>
          )}
        </>
      )}
      {roster.can_read ? (
        <Tabs
          key={revision}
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
        <Alert
          type="info"
          title="无数据查看权限，请联系管理员。"
        />
      )}
      <Modal
        title="提报项目出勤"
        open={open}
        onCancel={() => setOpen(false)}
        footer={null}
        destroyOnHidden
        width={1200}
        style={{ top: 24, maxWidth: "calc(100vw - 32px)" }}
        styles={{
          body: { maxHeight: "calc(100dvh - 160px)", overflowY: "auto" },
        }}
      >
        {open && (
          <AttendanceSubmit roster={roster} onSaved={saved} onDenied={deny} />
        )}
      </Modal>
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
function AttendanceList({
  navigate,
  initialProjectId,
  initialMonth = "",
}: {
  navigate: (path: string) => void;
  initialProjectId?: number;
  initialMonth?: string;
}) {
  const [search, setSearch] = useState(""),
    [projectPage, setProjectPage] = useState(1),
    [projectId, setProjectId] = useState<number | undefined>(initialProjectId),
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
      (signal: AbortSignal) =>
        attendanceApi.projects(search, (projectPage - 1) * 20, signal),
      [search, projectPage],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const root = useRef<HTMLDivElement>(null);
  useStickyStack(root, caps.data && projects.data ? projectMonthLayers : undefined);
  if (!caps.data)
    return <ResourceState error={caps.error} reload={caps.reload} />;
  if (!projects.data)
    return <ResourceState error={projects.error} reload={projects.reload} />;
  const month = chosenMonth || caps.data.selectable_months[0],
    selectedId = projectId || projects.data.items[0]?.project_id;
  return (
    <Card ref={root}>
      <div className="attendance-toolbar">
        <Input.Search
          aria-label="搜索出勤项目"
          placeholder="项目编号或名称"
          onSearch={(value) => {
            setSearch(value);
            setProjectPage(1);
            setProjectId(undefined);
          }}
          style={{ width: 240 }}
        />
        <label>
          项目
          <select
            className="attendance-select"
            aria-label="出勤项目"
            value={selectedId || ""}
            onChange={(event) => setProjectId(Number(event.target.value))}
          >
            {projects.data.items.map((item) => (
              <option key={item.project_id} value={item.project_id}>
                {item.project_code} {item.project_name}
              </option>
            ))}
          </select>
        </label>
        <label>
          统计月
          <Input
            aria-label="统计月"
            type="month"
            value={month}
            onChange={(event) => setChosenMonth(event.target.value)}
          />
        </label>
        {projects.data.count > 20 && (
          <Space>
            <Button
              disabled={projectPage === 1}
              onClick={() => {
                setProjectPage(projectPage - 1);
                setProjectId(undefined);
              }}
            >
              上一页项目
            </Button>
            <Button
              disabled={projectPage * 20 >= projects.data.count}
              onClick={() => {
                setProjectPage(projectPage + 1);
                setProjectId(undefined);
              }}
            >
              下一页项目
            </Button>
          </Space>
        )}
      </div>
      <p>截止次月 3 日 23:59:59（上海时间），逾期需 HR 审核。</p>
      {selectedId && month ? (
        <ProjectMonth
          key={`${selectedId}-${month}`}
          projectId={selectedId}
          month={month}
          editableMonth={caps.data.selectable_months.includes(month)}
          navigate={navigate}
        />
      ) : (
        <Alert
          type="info"
          title="暂无可访问项目，请联系管理员。"
        />
      )}
    </Card>
  );
}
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
  if (path === "/attendance/batches")
    return canRead || canSubmit ? (
      <AttendanceBatchListPage navigate={navigate} />
    ) : (
      <PageState state="forbidden" />
    );
  if (path === "/attendance")
    return (
      <AttendanceWorkspace capabilities={capabilities} navigate={navigate} />
    );
  const workbench =
    /^\/attendance\/projects(?:\/(\d+))?(?:\/month\/(\d{4}-\d{2}))?$/.exec(
      path,
    );
  return workbench ? (
    <>
      <DetailPageHeader title="项目出勤" back={{ label: "返回出勤提报", onClick: () => navigate("/attendance") }} />
      <AttendanceList
        navigate={navigate}
        initialProjectId={workbench[1] ? Number(workbench[1]) : undefined}
        initialMonth={workbench[2]}
      />
    </>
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
        <Alert type="info" title="历史提报只读；新提报请用 PM 月度表。" />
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
      <AttendanceBatchListPage navigate={navigate} />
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
            back={{ label: "返回月度出勤", onClick: () => {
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
