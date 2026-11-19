import { useCallback, useEffect, useRef, useState } from "react";
import { useStickyStack } from "@mmos/ui";
import {
  Alert,
  App,
  Button,
  Card,
  DatePicker,
  Input,
  Modal,
  Select,
  Segmented,
  Space,
  Table,
  Tag,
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
import { AttendanceSubmit } from "./AttendanceSubmit";
import { AttendanceBatchSubmit } from "./AttendanceBatchSubmit";
import { AttendanceBatchHistory } from "./AttendanceBatchHistory";
import { AttendanceSummary } from "./AttendanceDetail";
import { AttendanceStatus } from "./AttendanceStatus";
import { sourceLabel } from "./presentation";
import "../output-attendance/workspace.css";
import "./attendance.css";
import { useAttendanceClockRefresh } from "../attendance-test-clock/context";
const historyLayers = [":scope > .oa-toolbar"];
const effectiveLabels: Record<string, string> = {
  ALL_EFFECTIVE: "全部有效",
  PARTIALLY_EFFECTIVE: "部分有效",
  REPLACED: "已被替换",
  NOT_EFFECTIVE: "未生效",
};
function SubmitRoster({
  projectId,
  month,
  saved,
  denied,
}: {
  projectId: number;
  month: string;
  saved: (value: Schema["AttendanceSubmissionOut"]) => void;
  denied: (error: Error) => void;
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
    <AttendanceSubmit roster={state.data} onSaved={saved} onDenied={denied} />
  ) : (
    <Alert type="warning" title="当前项目无提报权限，请重新选择项目。" />
  );
}
function ManualSubmitDialog({
  saved,
  denied,
}: {
  saved: (value: Schema["AttendanceSubmissionOut"]) => void;
  denied: (error: Error) => void;
}) {
  const [search, setSearch] = useState(""),
    [page, setPage] = useState(1),
    [projectId, setProjectId] = useState<number>(),
    [chosenMonth, setChosenMonth] = useState("");
  const [result, setResult] = useState<Schema["AttendanceSubmissionOut"]>();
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
        attendanceApi.projects(search, (page - 1) * 20, signal),
      [search, page],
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
              setPage(1);
            }}
            loading={projects.loading}
            options={
              projects.data?.items
                .filter((item) => item.can_submit)
                .map((item) => ({
                  value: item.project_id,
                  label: item.project_name,
                })) || []
            }
            onChange={(value) => {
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
      {projects.data && projects.data.count > 20 && (
        <Space>
          <Button disabled={page === 1} onClick={() => setPage(page - 1)}>
            上一页项目
          </Button>
          <span>第 {page} 页</span>
          <Button
            disabled={page * 20 >= projects.data.count}
            onClick={() => setPage(page + 1)}
          >
            下一页项目
          </Button>
        </Space>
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
          denied={denied}
          saved={(value) => {
            if (value.read_status === "FAILED") setResult(value);
            else saved(value);
          }}
        />
      )}
    </Space>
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
            offset: (page - 1) * 20,
            limit: 20,
          },
          signal,
        ),
      [search, month, read, approval, effective, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const reload = state.reload;
  useEffect(() => {
    if (revision) reload();
  }, [revision, reload]);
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
          scroll={{ x: 1950 }}
          pagination={{
            current: page,
            total: state.data.count,
            pageSize: 20,
            showSizeChanger: false,
            onChange: setPage,
          }}
          locale={{ emptyText: "暂无出勤提报记录" }}
          columns={[
            {
              title: "项目编号",
              dataIndex: "project_code",
              fixed: "left",
              width: 125,
            },
            { title: "项目名称", dataIndex: "project_name", width: 200 },
            {
              title: "PM",
              dataIndex: "pm_name",
              width: 100,
              render: (value) => value || "—",
            },
            { title: "统计月", dataIndex: "month", width: 110 },
            {
              title: "提交方式",
              dataIndex: "source_kind",
              width: 110,
              render: sourceLabel,
            },
            { title: "提交人", dataIndex: "actor_name", width: 100 },
            {
              title: "提交时间",
              dataIndex: "submitted_at",
              width: 180,
              render: formatDateTime,
            },
            {
              title: "时限",
              dataIndex: "late",
              width: 85,
              render: (value) => (
                <Tag color={value ? "warning" : "success"}>
                  {value ? "逾期" : "按时"}
                </Tag>
              ),
            },
            {
              title: "读取状态",
              dataIndex: "read_status",
              width: 110,
              render: (value) => <AttendanceStatus value={value} />,
            },
            {
              title: "审批状态",
              dataIndex: "approval_status",
              width: 110,
              render: (value) => <AttendanceStatus value={value} />,
            },
            {
              title: "生效情况",
              dataIndex: "effective_status",
              width: 120,
              render: (value) => <Tag>{effectiveLabels[value] || "—"}</Tag>,
            },
            {
              title: "批准人",
              dataIndex: "reviewer_name",
              width: 100,
              render: (value) => value || "—",
            },
            {
              title: "批准时间",
              dataIndex: "reviewed_at",
              width: 180,
              render: formatDateTime,
            },
            {
              title: "操作",
              width: 220,
              fixed: "right",
              render: (_, row) => (
                <Space>
                  {row.can_view_submission && (
                    <Button
                      size="small"
                      onClick={() =>
                        navigate(`/attendance/submissions/${row.id}`)
                      }
                    >
                      人员条目
                    </Button>
                  )}
                  <Button
                    size="small"
                    onClick={() =>
                      navigate(
                        `/attendance/projects/${row.project_id}/month/${row.month}`,
                      )
                    }
                  >
                    项目工作台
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
export function AttendanceWorkspace({
  capabilities,
  navigate,
}: {
  capabilities: Capabilities;
  navigate: (path: string) => void;
}) {
  const [open, setOpen] = useState(false),
    [method, setMethod] = useState("BATCH"),
    [revision, setRevision] = useState(0),
    [batchRevision, setBatchRevision] = useState(0),
    [error, setError] = useState<Error>();
  const { message } = App.useApp();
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
      setOpen(false);
      setError(undefined);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const denied = useCallback(() => {
    setOpen(false);
    setError(new Error("当前出勤访问权限已变化，请重新打开提报。"));
  }, []);
  return (
    <Card className="oa-work-card" variant="borderless">
      <div className="oa-toolbar">
        <strong>出勤提报记录</strong>
        <Space wrap>
          {canSubmit && (
            <Button
              type="primary"
              onClick={() => {
                setError(undefined);
                setMethod("BATCH");
                setOpen(true);
              }}
            >
              提交出勤
            </Button>
          )}
          <Button onClick={() => navigate("/attendance/projects")}>
            项目工作台
          </Button>
        </Space>
      </div>
      {error && <Alert type="error" title={error.message} />}
      {(canRead || canSubmit) && (
        <AttendanceBatchHistory
          revision={batchRevision}
          navigate={navigate}
          confirmed={() => {
            setRevision((current) => current + 1);
            refreshTodos();
          }}
        />
      )}
      {canRead ? (
        <HistoryList navigate={navigate} revision={revision} />
      ) : (
        <Alert
          type="info"
          title="无数据查看权限，请联系管理员。"
        />
      )}
      {open && canSubmit && (
        <Modal
          title="提交出勤"
          open
          footer={null}
          destroyOnHidden
          width={1200}
          style={{ top: 24, maxWidth: "calc(100vw - 32px)" }}
          styles={{
            body: { maxHeight: "calc(100dvh - 160px)", overflowY: "auto" },
          }}
          onCancel={() => setOpen(false)}
        >
          <Segmented
            className="attendance-method"
            value={method}
            options={[
              { value: "BATCH", label: "在线整表" },
              { value: "MANUAL", label: "单项目提报" },
            ]}
            onChange={setMethod}
          />
          {method === "BATCH" ? (
            <AttendanceBatchSubmit
              navigate={navigate}
              onDenied={denied}
              onCreated={() => setBatchRevision((current) => current + 1)}
              onConfirmed={() => {
                setBatchRevision((current) => current + 1);
                setRevision((current) => current + 1);
                refreshTodos();
              }}
            />
          ) : (
            <ManualSubmitDialog
              denied={denied}
              saved={(value) => {
                setOpen(false);
                setRevision((current) => current + 1);
                refreshTodos();
                void message.info(
                  ["QUEUED", "RUNNING"].includes(value.read_status)
                    ? "已受理，等待在线读取"
                    : value.approval_status === "PENDING_REVIEW"
                      ? "提报已提交，等待 HR 审核"
                      : "提报已处理，请查看生效情况",
                );
              }}
            />
          )}
        </Modal>
      )}
    </Card>
  );
}
