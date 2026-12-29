import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  Button,
  Collapse,
  Descriptions,
  Modal,
  Select,
  Table,
  Tag,
  Tooltip,
  Typography,
} from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { DetailPageHeader, useStickyStack } from "@mmos/ui";
import { useReturnOrigin } from "../../shared/navigation/pilotNavigation";
import { useClampPage } from "../../shared/navigation/usePersistedState";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import type { Schema } from "../projects/api";
import "./OutputTasks.css";
import { diagnosticCategories, diagnosticLocation } from "./diagnostics";
import { OutputDiagnosticSummary } from "./OutputDiagnosticSummary";
import { OutputErrorExport } from "./OutputErrorExport";
import { useOutputPolling } from "./useOutputPolling";
import { outputApi } from "./api";
import { outputValue } from "./presentation";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { outputJobStatus, outputError } from "./presentation";
const errorLayers = [":scope > .output-job-error-header"];

function JobStatus({ job }: { job: Schema["OutputJobOut"] }) {
  const { status } = job;
  const color = status === "FAILED" || status === "REJECTED" ? "error"
    : status === "PARTIAL" || status === "PENDING_APPROVAL" ? "warning"
    : status === "SUCCEEDED" ? "success"
    : status === "CANCELED" ? "default" : "processing";
  return <Tag color={color}>{outputJobStatus(job)}</Tag>;
}
function JobCounts({ job, compact = false, unread = false }: { job: Schema["OutputJobOut"]; compact?: boolean; unread?: boolean }) {
  return <dl className={compact ? "output-job-counts output-job-counts--compact" : "output-job-counts"}>
    {([
      ["处理", job.processed_count], ["更新", job.updated_count],
      ["异常", job.error_count], ["删除", job.deleted_count],
    ] as const).map(([label, count]) => <div key={label} className={label === "异常" && count > 0 ? "output-job-count--error" : undefined}>
      <dt>{label}</dt><dd>{unread && label === "处理" ? "未获取" : count.toLocaleString()}</dd>
    </div>)}
  </dl>;
}
export function OutputTasks({
  projectId,
  page: controlledPage,
  onPageChange,
  navigate,
}: {
  projectId: number;
  page?: number;
  onPageChange?: (page: number) => void;
  navigate: (path: string) => void;
}) {
  const [localPage, setLocalPage] = useState(1);
  const page = controlledPage ?? localPage;
  const setPage = onPageChange ?? setLocalPage;
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        outputApi.jobs(
          projectId,
          { offset: (page - 1) * 20, limit: 20 },
          signal,
        ),
      [projectId, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useClampPage(state.data?.count, page, 20, setPage);
  const running = state.data?.items.some((job) =>
    ["QUEUED", "RUNNING"].includes(job.status),
  );
  useOutputPolling(Boolean(running), state.data, state.reload);
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  return (
    <Table
      sticky
      className="output-job-list"
      size="small"
      rowKey="id"
      scroll={{ x: 1030 }}
      dataSource={state.data.items}
      pagination={{
        current: page,
        total: state.data.count,
        pageSize: 20,
        showSizeChanger: false,
        hideOnSinglePage: true,
        showTotal: (total) => `共 ${total} 个任务`,
        onChange: setPage,
      }}
      columns={[
        {
          title: "任务", width: 86,
          render: (_, job) => <><Button type="link" onClick={() => navigate(`/outputs/jobs/${job.id}`)}>#{job.id}</Button><div className="output-job-secondary">来源 v{job.source_version}</div></>,
        },
        {
          title: "状态",
          width: 150,
          dataIndex: "status",
          render: (_, job) => <><JobStatus job={job} /><div>{job.attempt} / {job.max_attempts ?? 4} 次</div>{job.error_code && <Tooltip title={(job.error_message || outputError(job.error_code))}><div className="output-job-failure" tabIndex={0}>{(job.error_message || outputError(job.error_code))}</div></Tooltip>}</>,
        },
        {
          title: "同步日期", width: 208,
          render: (_, job) => <span className="output-job-date">{job.date_from} 至 {job.date_to}</span>,
        },
        {
          title: "删除校验", width: 100,
          render: (_, job) => <Tooltip title={job.deletion_status === "VERIFIED" ? "删除已核实" : "删除待核实，原记录保留"}><Tag color={job.deletion_status === "VERIFIED" ? "success" : "default"}>{job.deletion_status === "VERIFIED" ? "已核实" : "待核实"}</Tag></Tooltip>,
        },
        {
          title: "同步结果", width: 240,
          render: (_, job) => <JobCounts job={job} compact />,
        },
        { title: "操作人", dataIndex: "actor_name", width: 140, render: outputValue },
        {
          title: "发起时间", width: 150,
          dataIndex: "requested_at",
          render: (value) => <span className="output-job-time">{formatDateTime(value)}</span>,
        },
      ]}
    />
  );
}
export function OutputJobDetail({
  jobId,
  navigate,
}: {
  jobId: number;
  navigate: (path: string) => void;
}) {
  const origin = useReturnOrigin(`output-job:${jobId}`);
  const [page, setPage] = useState(1);
  const [category, setCategory] = useState("");
  const [field, setField] = useState("");
  const [fields, setFields] = useState<Record<string, unknown>>();
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => category || field
        ? outputApi.job(jobId, (page - 1) * 20, signal, true, category, field)
        : outputApi.job(jobId, (page - 1) * 20, signal),
      [jobId, page, category, field],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useClampPage(state.data?.error_count, page, 20, setPage);
  useEffect(() => {
    const clear = () => setFields(undefined);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const status = state.data?.job.status;
  const errorsRoot = useRef<HTMLElement>(null);
  useStickyStack(errorsRoot, state.data ? errorLayers : undefined);
  useOutputPolling(
    Boolean(status && ["QUEUED", "RUNNING"].includes(status)),
    state.data,
    state.reload,
  );
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  const { job, errors, error_count } = state.data;
  const attempts = state.data.schema_attempts || [];
  const latestAttempt = [...attempts].sort((a, b) => b.attempt - a.attempt)[0];
  const schemaFailed = latestAttempt?.status === "FAILED";
  const backTarget = origin?.pathname === "/outputs"
    ? { label: "返回产出收集", path: "/outputs" }
    : origin && /^\/workbench\/reports\/[1-9]\d*$/.test(origin.pathname)
      ? { label: "返回周报详情", path: origin.path }
      : { label: "返回项目产出", path: `/outputs/projects/${job.project_id}` };
  const syncTimeLabel = formatDateTime(job.requested_at);
  const taskTitle = `${job.project_name || "产出项目"} · 产出同步任务${syncTimeLabel && syncTimeLabel !== "—" ? `（${syncTimeLabel}）` : ""}`;
  return (
    <section className="output-job-detail" aria-label="同步任务详情">
      <DetailPageHeader
        title={taskTitle}
        back={{ label: backTarget.label, onClick: () => navigate(backTarget.path) }}
        status={<JobStatus job={job} />}
        description={`同步日期：${job.date_from} 至 ${job.date_to}`}
        actions={<Button icon={<ReloadOutlined aria-hidden />} onClick={state.reload}>刷新状态</Button>}
      />
      <Descriptions
        className="output-job-meta"
        size="small"
        column={{ xs: 1, sm: 2, lg: 4 }}
        items={[
          {
            key: "dates",
            label: "同步日期",
            children: `${job.date_from} 至 ${job.date_to}`,
          },
          { key: "actor", label: "操作人", children: outputValue(job.actor_name) },
          { key: "attempts", label: "执行次数 / 上限", children: `${job.attempt} / ${job.max_attempts ?? 4}` },
          ...(job.next_retry_at && !job.retry_exhausted && ["QUEUED", "RUNNING"].includes(job.status) ? [{ key: "retry", label: "预计下次重试", children: formatDateTime(job.next_retry_at) }] : []),
          {
            key: "requested",
            label: "发起时间",
            children: formatDateTime(job.requested_at),
          },
          {
            key: "finished",
            label: "完成时间",
            children: formatDateTime(job.finished_at),
          },
        ]}
      />
      <JobCounts job={job} unread={state.data.diagnostics?.evidence_status === "NOT_READ"} />
      {job.retry_exhausted && <Alert className="output-job-alert" showIcon type="error" title="已达到自动重试上限，请检查失败原因后重新同步。" />}
      {(job.error_code || job.status === "FAILED" || schemaFailed) && (
        <Alert
          className="output-job-alert" showIcon
          type={job.status === "FAILED" ? "error" : "warning"}
          title={job.error_message || (job.error_code ? outputError(job.error_code) : "同步失败，请检查来源授权与字段后重新同步。")}
        />
      )}
      <OutputDiagnosticSummary detail={state.data} />
      <section ref={errorsRoot} className="output-job-errors" aria-label="异常记录">
      <div className="output-job-error-header">
        <h2>异常记录 <span>{error_count}</span></h2>
        {(job.error_count > 0 || error_count > 0 || category || field) && <div className="output-job-error-actions">
          <Select aria-label="异常类别筛选" value={category} style={{ minWidth: 170 }} options={[
            { value: "", label: "全部异常类别" },
            ...(state.data.diagnostics?.categories || []).map(item => ({ value: item.category, label: `${diagnosticCategories[item.category] || item.category}（${item.count}）` })),
          ]} onChange={value => { setCategory(value); setPage(1); }} />
          <ControlledSearchInput aria-label="异常字段筛选" placeholder="按字段筛选" value={field} style={{ width: 180 }} onSearch={value => { setField(value); setPage(1); }} />
          {(category || field) && <Button onClick={() => { setCategory(""); setField(""); setPage(1); }}>清除条件</Button>}
          <OutputErrorExport job={job} category={category} field={field} onDenied={state.deny} />
        </div>}
      </div>
      {error_count === 0 ? <div className="output-job-empty">{category || field ? "当前筛选下无异常记录" : "无异常记录"}</div> : <Table
        sticky
        rowKey="id"
        size="small"
        scroll={{ x: 1000 }}
        dataSource={errors}
        pagination={{
          current: page,
          total: error_count,
          pageSize: 20,
          showSizeChanger: false,
          hideOnSinglePage: true,
          showTotal: (total) => `共 ${total} 条`,
          onChange: setPage,
        }}
        columns={[
          { title: "来源位置", width: 180, render: (_, row) => diagnosticLocation(row) },
          {
            title: "字段问题",
            render: (_, row) => row.issues?.length ? <div className="output-row-issues">
              {row.issues.filter(issue => (!category || issue.category === category) && (!field || issue.field === field)).map((issue, index) => <div className="output-row-issue" key={`${issue.code}-${issue.field}-${index}`}>
                <div><strong>{issue.field || "字段未记录"}</strong><span className="output-job-secondary">{diagnosticCategories[issue.category] || issue.category}</span></div>
                <Descriptions size="small" column={1} items={[
                  { key: "value", label: "来源值", children: issue.source_value || (issue.field ? "空值" : "未记录") },
                  { key: "reason", label: "原因", children: outputError(issue.code) },
                  ...(issue.expected ? [{ key: "expected", label: "预期格式", children: issue.expected }] : []),
                  ...(issue.advice ? [{ key: "advice", label: "修复建议", children: issue.advice }] : []),
                ]} />
              </div>)}
            </div> : outputError(row.code),
          },
          {
            title: "操作",
            width: 100,
            render: (_, row) => (
              <Button type="link" onClick={() => setFields(row.raw_fields)}>
                来源字段
              </Button>
            ),
          },
        ]}
      />}
      </section>
      <Collapse className="output-job-diagnostics" ghost items={[{
        key: "diagnostics", label: "同步诊断信息", children: <>
          <Descriptions size="small" column={{ xs: 1, sm: 3 }} items={[
            { key: "attempt", label: "执行次数", children: job.attempt },
            { key: "delete", label: "删除校验", children: job.deletion_status === "VERIFIED" ? "删除已核实" : "删除待核实，原记录保留" },
          ]} />
          {attempts.map(attempt => <section key={attempt.attempt} className="output-job-attempt">
            <h3>第 {attempt.attempt} 次字段校验 <Tag color={attempt.status === "FAILED" ? "error" : attempt.status === "VALIDATED" ? "success" : "processing"}>{attempt.status === "FAILED" ? "失败" : attempt.status === "VALIDATED" ? "通过" : "读取中"}</Tag></h3>
            {attempt.read_mode === "CALCULATED" && <p className="output-job-note">计算结果读取 · 缺失记录保留</p>}
            <div className="output-job-schema">
              <div><h4>实际表头</h4><div className="output-job-columns">{attempt.actual_columns?.length ? attempt.actual_columns.map((column, index) => <Tag key={`${index}-${column}`}>{column}</Tag>) : <Typography.Text type="secondary">尚未读取到有效表头</Typography.Text>}</div></div>
              <div><h4>字段映射</h4>{Object.keys(attempt.field_mapping).length ? <Table size="small" pagination={false} rowKey="target" dataSource={Object.entries(attempt.field_mapping).map(([target, source]) => ({ target, source }))} columns={[{ title: "系统字段", dataIndex: "target" }, { title: "源表字段", dataIndex: "source" }]} /> : <Typography.Text type="secondary">使用系统标准列名</Typography.Text>}</div>
            </div>
            {Boolean(attempt.missing_columns?.length) && <p className="output-job-note">缺失列：{attempt.missing_columns?.join("、")}</p>}
          </section>)}
        </>,
      }]} />
      <Modal
        title="异常来源字段"
        open={Boolean(fields)}
        destroyOnHidden
        onCancel={() => setFields(undefined)}
        footer={null}
        style={{ maxWidth: "calc(100vw - 32px)" }}
      >
        <Descriptions
          column={1}
          items={Object.entries(fields || {}).map(([key, value]) => ({
            key,
            label: key,
            children: (
              <span style={{ overflowWrap: "anywhere" }}>
                {outputValue(value)}
              </span>
            ),
          }))}
        />
      </Modal>
    </section>
  );
}
