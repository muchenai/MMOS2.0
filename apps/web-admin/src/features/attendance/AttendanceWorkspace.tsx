import { useCallback, useEffect, useRef, useState } from "react";
import { useStickyStack } from "@mmos/ui";
import {
  Alert,
  Button,
  Card,
  DatePicker,
  Input,
  Modal,
  Radio,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Tooltip,
} from "antd";
import dayjs from "dayjs";
import type { Capabilities, Schema } from "../projects/api";
import { ApiError } from "../projects/api";
import {
  hasBusinessAccess,
  PERMISSIONS_CHANGED_EVENT,
} from "../projects/permissions";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { refreshTodos } from "../todos/api";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { attendanceApi } from "./api";
import { AttendanceSubmit, type SubmitMethod } from "./AttendanceSubmit";
import { AttendanceBatchSubmit } from "./AttendanceBatchSubmit";
import { AttendanceSummary } from "./AttendanceDetail";
import { AttendanceStatus } from "./AttendanceStatus";
import { AttendanceBatchListPage } from "./AttendanceBatchHistory";
import {
  AttendanceProjectPane,
  type ProjectContext,
} from "./AttendanceProjects";
import { useRevisionReload } from "./useRevisionReload";
import { attendanceProjectPath } from "./paths";
import { sourceLabel } from "./presentation";
import "../output-attendance/workspace.css";
import "./attendance.css";
import { useAttendanceClockRefresh } from "../attendance-test-clock/context";
const historyLayers = [":scope > .oa-toolbar"];
const shellLayers = [
  ":scope > .ant-card-body > .attendance-shell-tabs > .ant-tabs-nav",
];
const PAGE = 20;
const effectiveLabels: Record<string, string> = {
  ALL_EFFECTIVE: "全部有效",
  PARTIALLY_EFFECTIVE: "部分有效",
  REPLACED: "已被替换",
  NOT_EFFECTIVE: "未生效",
};
type Submission = Schema["AttendanceSubmissionOut"];
type ProjectOption = { value: number; label: string };
type Method = "BATCH" | SubmitMethod;
type DialogDefaults = { method: Method; project?: ProjectOption; month?: string };
const methodOptions: { value: Method; label: string }[] = [
  { value: "BATCH", label: "多项目整表导入（飞书）" },
  { value: "ONLINE", label: "单项目 · 飞书表格导入" },
  { value: "ROSTER", label: "单项目 · 手工填报" },
];
function SubmitRoster({
  projectId,
  month,
  method,
  saved,
  denied,
  onPendingChange,
}: {
  projectId: number;
  month: string;
  method: SubmitMethod;
  saved: (value: Submission) => void;
  denied: (error: Error) => void;
  onPendingChange: (pending: boolean) => void;
}) {
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => attendanceApi.roster(projectId, month, signal),
      [projectId, month],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useEffect(() => {
    if (
      state.error instanceof ApiError &&
      [401, 403, 404].includes(state.error.status)
    )
      denied(state.error);
  }, [state.error, denied]);
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  return state.data.can_submit ? (
    <AttendanceSubmit
      roster={state.data}
      method={method}
      compactContext
      onPendingChange={onPendingChange}
      onSaved={saved}
      onDenied={denied}
    />
  ) : (
    <Alert type="warning" title="当前项目无提报权限，请重新选择项目。" />
  );
}
function ManualSubmitDialog({
  method,
  initialProject,
  initialMonth = "",
  saved,
  denied,
  onPendingChange,
}: {
  method: SubmitMethod;
  initialProject?: ProjectOption;
  initialMonth?: string;
  saved: (value: Submission) => void;
  denied: (error: Error) => void;
  onPendingChange: (pending: boolean) => void;
}) {
  const [search, setSearch] = useState(""),
    [offset, setOffset] = useState(0),
    [projectId, setProjectId] = useState(initialProject?.value),
    [picked, setPicked] = useState(initialProject),
    [chosenMonth, setChosenMonth] = useState(initialMonth);
  const [result, setResult] = useState<Submission>();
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
  const error = caps.error || projects.error;
  useEffect(() => {
    if (error instanceof ApiError && [401, 403, 404].includes(error.status))
      denied(error);
  }, [error, denied]);
  if (!chosenMonth && caps.data?.selectable_months[0]) setChosenMonth(caps.data.selectable_months[0]);
  if (!caps.data)
    return <ResourceState error={caps.error} reload={caps.reload} />;
  const month = chosenMonth || caps.data.selectable_months[0];
  if (!caps.data.can_submit)
    return <Alert type="warning" title="当前无提报权限。" />;
  const options: ProjectOption[] =
    projects.data?.items
      .filter((item) => item.can_submit)
      .map((item) => ({ value: item.project_id, label: item.project_name })) ||
    [];
  if (picked && !options.some((option) => option.value === picked.value))
    options.unshift(picked);
  const count = projects.data?.count ?? 0;
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <div className="oa-detail-toolbar attendance-submit-toolbar">
        <label className="attendance-submit-project-field">
          提报项目
          <Select
            aria-label="提报项目"
            className="attendance-submit-project-select"
            classNames={{ popup: { root: "attendance-submit-project-popup" } }}
            virtual={false}
            showSearch
            filterOption={false}
            placeholder="搜索并选择项目"
            value={projectId}
            onSearch={(value) => {
              setSearch(value);
              setOffset(0);
            }}
            loading={projects.loading}
            options={options}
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
            onChange={(value) => {
              setPicked(options.find((option) => option.value === value));
              setProjectId(value);
              setResult(undefined);
            }}
          />
        </label>
        <label>
          提报月份
          <DatePicker
            aria-label="提报月份"
            picker="month"
            allowClear={false}
            value={dayjs(month)}
            disabledDate={(value) =>
              !caps.data!.selectable_months.includes(value.format("YYYY-MM"))
            }
            onChange={(value) => {
              if (value) {
                setChosenMonth(value.format("YYYY-MM"));
                setResult(undefined);
              }
            }}
          />
        </label>
      </div>
      {projects.error && (
        <ResourceState error={projects.error} reload={projects.reload} />
      )}
      {result && (
        <>
          <Alert
            type="error"
            title="本次未有有效行，输入已保留，请修正后再次提报。"
          />
          <AttendanceSummary submission={result} />
        </>
      )}
      {month && !caps.data.selectable_months.includes(month) && <Alert type="warning" title="当前月份已不可提报，请重新选择月份。" />}
      {projectId && month && caps.data.selectable_months.includes(month) && (
        <SubmitRoster
          key={`${projectId}-${month}`}
          projectId={projectId}
          month={month}
          method={method}
          denied={denied}
          onPendingChange={onPendingChange}
          saved={(value) => {
            if (value.read_status === "FAILED") setResult(value);
            else saved(value);
          }}
        />
      )}
    </Space>
  );
}
/** One dialog, one level of choices: whole sheet, or one project from Feishu or by hand. */
function SubmitDialog({
  defaults,
  navigate,
  denied,
  saved,
  batchConfirmed,
  close,
}: {
  defaults: DialogDefaults;
  navigate: (path: string) => void;
  denied: (error: Error) => void;
  saved: (value: Submission) => void;
  batchConfirmed: () => void;
  close: () => void;
}) {
  const [method, setMethod] = useState<Method>(defaults.method),
    [pending, setPending] = useState(false);
  return (
    <Modal
      title="提报出勤"
      open
      footer={null}
      destroyOnHidden
      width={1200}
      style={{ top: 24, maxWidth: "calc(100vw - 32px)" }}
      styles={{
        body: { maxHeight: "calc(100dvh - 160px)", overflowY: "auto" },
      }}
      onCancel={close}
    >
      <Radio.Group
        aria-label="提报方式"
        className="attendance-method"
        optionType="button"
        buttonStyle="solid"
        value={method}
        disabled={pending}
        options={methodOptions}
        onChange={(event) => setMethod(event.target.value as Method)}
      />
      {method === "BATCH" ? (
        <AttendanceBatchSubmit
          navigate={navigate}
          onDenied={denied}
          onCreated={() => undefined}
          onConfirmed={batchConfirmed}
        />
      ) : (
        <ManualSubmitDialog
          method={method}
          initialProject={defaults.project}
          initialMonth={defaults.month}
          denied={denied}
          saved={saved}
          onPendingChange={setPending}
        />
      )}
    </Modal>
  );
}
function Stacked({ main, sub }: { main: React.ReactNode; sub: React.ReactNode }) {
  return (
    <div className="oa-project-name">
      <strong>{main}</strong>
      <small>{sub}</small>
    </div>
  );
}
export function HistoryList({
  navigate,
  revision,
}: {
  navigate: (path: string) => void;
  revision: number;
}) {
  const root = useRef<HTMLDivElement>(null);
  useStickyStack(root, historyLayers);
  const [search, setSearch] = useState(""),
    [page, setPage] = useState(1),
    [month, setMonth] = useState(""),
    [read, setRead] = useState(""),
    [approval, setApproval] = useState(""),
    [effective, setEffective] = useState("");
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        attendanceApi.workspace(
          {
            search,
            month,
            read_status: read,
            approval_status: approval,
            effective_status: effective,
            offset: (page - 1) * PAGE,
            limit: PAGE,
          },
          signal,
        ),
      [search, month, read, approval, effective, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useRevisionReload(revision, state.reload);
  const change = (setter: (value: string) => void) => (value: string) => {
    setter(value);
    setPage(1);
  };
  return (
    <div ref={root}>
      <div className="oa-toolbar">
        <Input.Search
          aria-label="出勤记录搜索"
          placeholder="搜索项目编号、名称或 PM"
          allowClear
          style={{ width: 260 }}
          onSearch={change(setSearch)}
        />
        <DatePicker
          aria-label="出勤统计月筛选"
          picker="month"
          value={month ? dayjs(month) : null}
          onChange={(value) => {
            setMonth(value?.format("YYYY-MM") || "");
            setPage(1);
          }}
        />
        <Select
          aria-label="读取状态筛选"
          value={read}
          style={{ width: 145 }}
          onChange={change(setRead)}
          options={[
            { value: "", label: "全部读取状态" },
            ...["QUEUED", "RUNNING", "SUCCEEDED", "PARTIAL", "FAILED"].map(
              (value) => ({ value, label: <AttendanceStatus value={value} /> }),
            ),
          ]}
        />
        <Select
          aria-label="审批状态筛选"
          value={approval}
          style={{ width: 145 }}
          onChange={change(setApproval)}
          options={[
            { value: "", label: "全部审批状态" },
            ...["NOT_REQUIRED", "PENDING_REVIEW", "APPROVED", "REJECTED"].map(
              (value) => ({ value, label: <AttendanceStatus value={value} /> }),
            ),
          ]}
        />
        <Select
          aria-label="生效情况筛选"
          value={effective}
          style={{ width: 145 }}
          onChange={change(setEffective)}
          options={[
            { value: "", label: "全部生效情况" },
            ...Object.entries(effectiveLabels).map(([value, label]) => ({
              value,
              label,
            })),
          ]}
        />
      </div>
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table
          sticky
          className="oa-scroll-table"
          size="small"
          rowKey="id"
          dataSource={state.data.items}
          scroll={{ x: 1260 }}
          pagination={{
            current: page,
            total: state.data.count,
            pageSize: PAGE,
            showSizeChanger: false,
            onChange: setPage,
          }}
          locale={{ emptyText: "暂无出勤提报记录" }}
          columns={[
            {
              title: "项目",
              key: "project",
              fixed: "left",
              width: 220,
              render: (_, row) => (
                <Stacked main={row.project_name} sub={row.project_code} />
              ),
            },
            { title: "统计月", dataIndex: "month", width: 100 },
            {
              title: "PM",
              dataIndex: "pm_name",
              width: 100,
              render: (value) => value || "—",
            },
            {
              title: "提交",
              key: "submitted",
              width: 200,
              render: (_, row) => (
                <Stacked
                  main={`${row.actor_name || "—"} · ${sourceLabel(row.source_kind)}`}
                  sub={
                    <>
                      {formatDateTime(row.submitted_at)}
                      {row.late && (
                        <Tag color="warning" className="attendance-late-tag">
                          逾期
                        </Tag>
                      )}
                    </>
                  }
                />
              ),
            },
            {
              title: "读取状态",
              dataIndex: "read_status",
              width: 100,
              render: (value) => <AttendanceStatus value={value} />,
            },
            {
              title: "审批状态",
              dataIndex: "approval_status",
              width: 100,
              render: (value) => <AttendanceStatus value={value} />,
            },
            {
              title: "生效情况",
              dataIndex: "effective_status",
              width: 110,
              render: (value) => <Tag>{effectiveLabels[value] || "—"}</Tag>,
            },
            {
              title: "批准",
              key: "reviewed",
              width: 170,
              render: (_, row) =>
                row.reviewer_name ? (
                  <Stacked
                    main={row.reviewer_name}
                    sub={formatDateTime(row.reviewed_at)}
                  />
                ) : (
                  "—"
                ),
            },
            {
              title: "操作",
              width: 160,
              fixed: "right",
              render: (_, row) => (
                <Space size={0}>
                  {row.can_view_submission && (
                    <Button
                      type="link"
                      size="small"
                      onClick={() =>
                        navigate(`/attendance/submissions/${row.id}`)
                      }
                    >
                      查看详情
                    </Button>
                  )}
                  <Button
                    type="link"
                    size="small"
                    onClick={() =>
                      navigate(
                        `/attendance/projects/${row.project_id}/month/${row.month}`,
                      )
                    }
                  >
                    项目出勤
                  </Button>
                </Space>
              ),
            },
          ]}
        />
      )}
    </div>
  );
}
function noticeText(value: Submission) {
  if (["QUEUED", "RUNNING"].includes(value.read_status))
    return "已受理，等待在线读取；稍后点击刷新查看结果。";
  if (value.approval_status === "PENDING_REVIEW")
    return "提报已提交，等待 HR 审核。";
  return "提报已处理，请查看生效情况。";
}
type LegacyTab = "records" | "projects" | "batches";
/**
 * Legacy attendance shell: three tabs on the existing URLs and one submit
 * entry in the tab bar, so records, projects and batches no longer jump away.
 */
export function AttendanceWorkspace({
  path = "/attendance",
  capabilities,
  navigate,
}: {
  path?: string;
  capabilities: Capabilities;
  navigate: (path: string) => void;
}) {
  const project = attendanceProjectPath.exec(path);
  const tab: LegacyTab = project
    ? "projects"
    : path === "/attendance/batches"
      ? "batches"
      : "records";
  const [dialog, setDialog] = useState<DialogDefaults>(),
    [revision, setRevision] = useState(0),
    [error, setError] = useState<Error>(),
    [notice, setNotice] = useState<Submission>(),
    [projectContext, setProjectContext] = useState<ProjectContext>(),
    [lastProject, setLastProject] = useState("/attendance/projects");
  const root = useRef<HTMLDivElement>(null);
  useStickyStack(root, shellLayers);
  const canRead = hasBusinessAccess(
      capabilities,
      "annotation.view_monthly_attendance",
    ),
    canSubmit = hasBusinessAccess(
      capabilities,
      "annotation.submit_monthly_attendance",
    );
  useEffect(() => {
    const clear = () => {
      setDialog(undefined);
      setError(undefined);
      setNotice(undefined);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const denied = useCallback(() => {
    setDialog(undefined);
    setError(new Error("当前出勤访问权限已变化，请重新打开提报。"));
  }, []);
  const reportProject = useCallback((value?: ProjectContext) => {
    setProjectContext(value);
    if (value)
      setLastProject(
        `/attendance/projects/${value.projectId}/month/${value.month}`,
      );
  }, []);
  const context = tab === "projects" ? projectContext : undefined;
  const blocked = !context
    ? ""
    : !context.editable
      ? "历史月份只读：仅本月和上月可提报"
      : !context.canSubmit
        ? "当前项目无提报权限"
        : "";
  const openSubmit = () => {
    setError(undefined);
    setNotice(undefined);
    setDialog(
      context
        ? {
            method: "ONLINE",
            project: { value: context.projectId, label: context.projectName },
            month: context.month,
          }
        : { method: "BATCH" },
    );
  };
  // React never sends hover events to a disabled button, so the reason hangs on a focusable wrapper.
  const submitButton =
    canSubmit &&
    (blocked ? (
      <Tooltip title={blocked} trigger={["hover", "focus"]}>
        <span className="attendance-disabled-action" tabIndex={0}>
          <Button type="primary" disabled>
            提报出勤
          </Button>
        </span>
      </Tooltip>
    ) : (
      <Button type="primary" onClick={openSubmit}>
        提报出勤
      </Button>
    ));
  return (
    <Card ref={root} className="oa-work-card attendance-shell" variant="borderless">
      <p className="attendance-shell-note">
        截止次月 3 日 23:59:59（上海时间），逾期需 HR 审核。
      </p>
      {error && (
        <Alert className="attendance-shell-alert" type="error" title={error.message} />
      )}
      {notice && (
        <Alert
          className="attendance-shell-alert"
          type={notice.approval_status === "PENDING_REVIEW" ? "warning" : "success"}
          showIcon
          closable={{ onClose: () => setNotice(undefined) }}
          title={noticeText(notice)}
          action={
            canRead && (
              <Button
                type="link"
                size="small"
                onClick={() => navigate(`/attendance/submissions/${notice.id}`)}
              >
                查看详情
              </Button>
            )
          }
        />
      )}
      <Tabs
        className="attendance-shell-tabs"
        activeKey={tab}
        destroyOnHidden
        onChange={(key) =>
          navigate(
            key === "projects"
              ? lastProject
              : key === "batches"
                ? "/attendance/batches"
                : "/attendance",
          )
        }
        tabBarExtraContent={
          <Space wrap>
            <Button onClick={() => setRevision((current) => current + 1)}>
              刷新
            </Button>
            {submitButton}
          </Space>
        }
        items={[
          {
            key: "records",
            label: "提报记录",
            children: canRead ? (
              <HistoryList navigate={navigate} revision={revision} />
            ) : (
              <Alert
                className="attendance-shell-alert"
                type="info"
                title="无数据查看权限，请联系管理员。"
              />
            ),
          },
          {
            key: "projects",
            label: "项目出勤",
            children: (
              <AttendanceProjectPane
                key={path}
                navigate={navigate}
                initialProjectId={project?.[1] ? Number(project[1]) : undefined}
                initialMonth={project?.[2]}
                revision={revision}
                onContext={reportProject}
              />
            ),
          },
          {
            key: "batches",
            label: "整表导入批次",
            children: (
              <AttendanceBatchListPage
                navigate={navigate}
                embedded
                revision={revision}
              />
            ),
          },
        ]}
      />
      {dialog && canSubmit && (
        <SubmitDialog
          defaults={dialog}
          navigate={navigate}
          denied={denied}
          close={() => setDialog(undefined)}
          batchConfirmed={() => {
            setRevision((current) => current + 1);
            refreshTodos();
          }}
          saved={(value) => {
            setDialog(undefined);
            setRevision((current) => current + 1);
            refreshTodos();
            setNotice(value);
          }}
        />
      )}
    </Card>
  );
}
