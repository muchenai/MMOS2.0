import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Modal, Space, Table, Tag, Typography } from "antd";
import { DateRangePicker } from "@mmos/ui";
import type { Dayjs } from "dayjs";
import { useMutation, useResource } from "../projects/useResource";
import {
  hrApi,
  type CandidateSyncInput,
  type CandidateSyncJob,
  type CandidateSyncPreviewInput,
  type CandidateSyncPreviewPage,
} from "./api";
import { candidateIssue, formatSourceTime } from "./candidateSourceLabels";

export type CandidateSyncPermissions = { view: boolean; sync: boolean; supplement: boolean };
type SyncFormValues = { name?: string; arrival?: [Dayjs | null, Dayjs | null] | null };
type PreviewItem = CandidateSyncPreviewPage["items"][number];
const previewStatusLabels: Record<PreviewItem["sync_status"], { label: string; color: string }> = {
  existing: { label: "已同步·可更新", color: "default" },
  new_internal: { label: "未同步·将新增", color: "processing" },
  new_external: { label: "外部·分流", color: "warning" },
  review: { label: "待核对", color: "warning" },
};
const kindLabels = {
  regular: "系统定时同步",
  refresh: "更新已有候选人",
  supplement: "按姓名/条件同步",
  arrival: "按到岗日期同步",
};
const stateLabels = {
  PENDING: "排队中",
  RUNNING: "同步中",
  PARTIAL: "已同步（需核对）",
  FAILED: "同步失败",
  SUCCEEDED: "完成",
};
const outcomeLabels: Record<string, string> = {
  created: "新增", updated: "已更新", unchanged: "无变化", external: "外部分流待处理", review: "待核对",
};

function formatSyncConditions(row: Pick<CandidateSyncJob, "kind" | "conditions">): string {
  const name = row.conditions?.name?.trim();
  const from = row.conditions?.arrival_from;
  const through = row.conditions?.arrival_through;
  const parts: string[] = [];
  if (name) parts.push(`姓名含「${name}」`);
  if (from && through) parts.push(`到岗 ${from} ~ ${through}`);
  if (parts.length > 0) return parts.join("，");
  if (row.kind === "refresh") return "全部已同步候选人";
  return "";
}

function formatSyncedCandidates(row: Pick<CandidateSyncJob, "candidate_names" | "total_items">): string {
  const names = row.candidate_names ?? [];
  const total = row.total_items ?? 0;
  if (names.length === 0) return total > 0 ? `共 ${total} 条记录` : "—";
  const joined = names.join("、");
  return total > names.length ? `${joined} 等 ${total} 人` : joined;
}
const inProgress = (state: string | undefined) => state === "PENDING" || state === "RUNNING";
const requestKey = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("");

export function CandidateSyncDialog({ permissions, close, refreshCandidates }: {
  permissions: CandidateSyncPermissions;
  close: () => void;
  refreshCandidates: () => void;
}) {
  const [{ name, arrival }, setFilters] = useState<SyncFormValues>({});
  const [jobId, setJobId] = useState<string>();
  const [resultPage, setResultPage] = useState(1);
  const [historyPage, setHistoryPage] = useState(1);
  const [accepted, setAccepted] = useState(false);
  const [error, setError] = useState("");
  const [previewAttempt, setPreviewAttempt] = useState(0);
  const [previewResult, setPreviewResult] = useState<{
    query: CandidateSyncPreviewInput;
    data?: CandidateSyncPreviewPage;
    error?: string;
  }>();
  const keys = useRef(new Map<string, string>());
  const watchingJobRef = useRef<string | undefined>(undefined);
  const loadHistory = useCallback((signal: AbortSignal) => permissions.view
    ? hrApi.candidateSyncJobs(historyPage, signal)
    : Promise.resolve(undefined), [permissions.view, historyPage]);
  const loadJob = useCallback((signal: AbortSignal) => jobId && permissions.view
    ? hrApi.candidateSyncJob(jobId, resultPage, signal)
    : Promise.resolve(undefined), [jobId, resultPage, permissions.view]);
  const history = useResource(loadHistory, {
    refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnError: true,
  });
  const job = useResource(loadJob, {
    refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnError: true,
  });
  const mutation = useMutation();
  const { reload: reloadHistory } = history;
  const { reload: reloadJob } = job;
  const normalizedName = permissions.supplement ? (name?.trim() || undefined) : undefined;
  const startDate = arrival?.[0]?.format("YYYY-MM-DD");
  const endDate = arrival?.[1]?.format("YYYY-MM-DD");
  const invalidRange = Boolean((startDate || endDate) && (!startDate || !endDate || startDate > endDate));
  const canPreview = !jobId && (permissions.sync || permissions.supplement) && !invalidRange;
  // Each change gets its own query identity, including a return to an earlier name or range.
  const previewQuery = useMemo<CandidateSyncPreviewInput | undefined>(() => {
    if (!canPreview || (!normalizedName && !startDate)) return;
    return {
      ...(normalizedName ? { name: normalizedName } : {}),
      ...(startDate && endDate ? { arrival_from: startDate, arrival_through: endDate } : {}),
    };
  }, [canPreview, normalizedName, startDate, endDate]);
  const preview = previewResult?.query === previewQuery ? previewResult : undefined;
  // Direct sync is available before the first preview. Once shown, both buttons use its query.
  const awaitingMatch = Boolean(previewQuery && previewResult && !preview?.data);

  useEffect(() => {
    if (!previewQuery) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void hrApi.previewCandidateSync(previewQuery, controller.signal).then(
        data => {
          if (!controller.signal.aborted) setPreviewResult({ query: previewQuery, data });
        },
        (failure: unknown) => {
          if (controller.signal.aborted) return;
          setPreviewResult({
            query: previewQuery,
            error: failure instanceof Error ? failure.message : "暂时无法查询飞书候选人表",
          });
        },
      );
    }, 450);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [previewQuery, previewAttempt]);
  const state = job.data?.state;
  const completeJobId = job.data?.id;
  useEffect(() => {
    if (!inProgress(state)) return;
    const timeout = window.setTimeout(reloadJob, 2000);
    return () => window.clearTimeout(timeout);
  }, [state, job.data, reloadJob]);
  useEffect(() => {
    if (!completeJobId || !state) return;
    if (inProgress(state)) {
      watchingJobRef.current = completeJobId;
      return;
    }
    if (watchingJobRef.current === completeJobId) {
      watchingJobRef.current = undefined;
      refreshCandidates();
      reloadHistory();
    }
  }, [completeJobId, state, refreshCandidates, reloadHistory]);

  function keyFor(identity: string) {
    const key = keys.current.get(identity) ?? requestKey();
    keys.current.set(identity, key);
    return key;
  }

  function openJob(id: string) {
    if (id === jobId) {
      if (resultPage !== 1) setResultPage(1);
      else reloadJob();
      return;
    }
    setJobId(id);
    setResultPage(1);
  }

  function submit(data: Omit<CandidateSyncInput, "request_key">) {
    setError("");
    const identity = JSON.stringify(data);
    void mutation.run(() => hrApi.requestCandidateSync({ ...data, request_key: keyFor(identity) }), receipt => {
      keys.current.delete(identity);
      watchingJobRef.current = receipt.id;
      setAccepted(true);
      openJob(receipt.id);
    });
  }

  function submitConditions(query: CandidateSyncPreviewInput) {
    submit({ ...query, kind: query.name || !permissions.sync ? "supplement" : "arrival" });
  }

  function submitUnified() {
    if (awaitingMatch) return;
    if (invalidRange) {
      setError("请选择完整的人员到岗日期区间。");
      return;
    }
    if (!normalizedName && !startDate) {
      setError(permissions.supplement
        ? "请填写姓名或选择完整的人员到岗日期区间。"
        : "请选择完整的人员到岗日期区间。");
      return;
    }
    submitConditions(preview?.query ?? { name: normalizedName, arrival_from: startDate, arrival_through: endDate });
  }

  function retry(current: CandidateSyncJob) {
    const identity = `retry:${current.id}`;
    void mutation.run(() => hrApi.retryCandidateSync(current.id, keyFor(identity)), receipt => {
      keys.current.delete(identity);
      watchingJobRef.current = receipt.id;
      setAccepted(true);
      openJob(receipt.id);
    });
  }

  return <Modal open centered width={1040} styles={{ body: { maxHeight: "72vh", overflowY: "auto" } }} title="从飞书同步候选人" footer={null} onCancel={close}>
    <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
      {(error || mutation.error || job.error || history.error) && <Alert type="error"
        title={error || mutation.error?.message || job.error?.message || history.error?.message} />}
      {accepted && (!state || inProgress(state)) && <Alert type="info" title="已提交同步，正在从飞书读取并更新候选人..." />}
      {(permissions.sync || permissions.supplement) && <>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          输入姓名关键字或选择人员到岗日期，系统会自动查询飞书候选人表并在下方预览匹配人员，核对后点「开始同步」即可拉取进系统；点「更新已有候选人」可刷新库内已有记录。
        </Typography.Text>
        <Form<SyncFormValues> layout="inline" onValuesChange={(_, values) => setFilters(values)} onFinish={submitUnified}>
          {permissions.supplement && <Form.Item name="name" label="姓名"><Input placeholder="姓名或关键字" maxLength={128} allowClear /></Form.Item>}
          <Form.Item name="arrival" label="人员到岗日期"><DateRangePicker allowEmpty={[true, true]} /></Form.Item>
          <Space wrap>
            <Button type="primary" htmlType="submit" disabled={awaitingMatch} loading={mutation.pending}>
              {permissions.sync && permissions.supplement ? "开始同步" : permissions.sync ? "按到岗日期同步" : "按条件同步"}
            </Button>
            {permissions.sync && <Button disabled={mutation.pending} onClick={() => submit({ kind: "refresh" })}>更新已有候选人</Button>}
          </Space>
        </Form>
      </>}
      {previewQuery && <div style={{ background: "#fafafa", border: "1px solid #f0f0f0", borderRadius: 8, padding: 12 }}>
        <Space orientation="vertical" size="small" style={{ width: "100%" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
            <Space wrap>
              <Typography.Text strong>飞书候选人匹配预览</Typography.Text>
              {preview?.data && <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                共匹配 {preview.data.total} 人{preview.data.has_more ? `（当前仅预览前 ${preview.data.items.length} 人）` : ""}
              </Typography.Text>}
            </Space>
            {preview?.data && preview.data.total > 0 && <Button type="primary" size="small" loading={mutation.pending}
              onClick={() => submitConditions(preview.query)}>确认同步进系统</Button>}
          </div>
          {preview?.error && <Alert type="error" title={preview.error} action={
            <Button size="small" disabled={mutation.pending} onClick={() => {
              setPreviewResult({ query: previewQuery });
              setPreviewAttempt(attempt => attempt + 1);
            }}>重新预览</Button>
          } />}
          {!preview?.error && <Table<PreviewItem> key={preview?.data ? "result" : "pending"} rowKey="record_id" size="small" loading={!preview?.data}
            dataSource={preview?.data?.items ?? []} pagination={false} scroll={{ x: 780 }}
            locale={{ emptyText: !preview?.data ? "正在查询飞书候选人表..." : "飞书候选人表中暂未找到匹配人员" }}
            columns={[
              { title: "姓名", dataIndex: "name", width: 112, render: value => value || "—" },
              { title: "招聘编号", dataIndex: "recruitment_number", width: 132, render: value => value || "待填写" },
              { title: "应聘岗位", dataIndex: "role", ellipsis: true, render: value => value || "—" },
              { title: "需求项目", dataIndex: "project", ellipsis: true, render: value => value || "—" },
              { title: "到岗日期", dataIndex: "arrival_date", width: 98, render: value => <span style={{ whiteSpace: "nowrap" }}>{value || "—"}</span> },
              { title: "飞书状态", dataIndex: "first_day_status", width: 112, ellipsis: true, render: value => value || "—" },
              {
                title: "系统状态",
                dataIndex: "sync_status",
                width: 120,
                render: (value: PreviewItem["sync_status"]) => {
                  const cfg = previewStatusLabels[value];
                  return <Tag color={cfg.color} style={{ marginInlineEnd: 0 }}>{cfg.label}</Tag>;
                },
              },
            ]} />}
        </Space>
      </div>}
      {permissions.view && !jobId && <>
        <div>
          <Typography.Text strong>同步历史记录</Typography.Text>
          <div>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              包含系统每日定时自动同步与手动同步记录，可点右侧「查看结果」查看具体人员。
            </Typography.Text>
          </div>
        </div>
        <Descriptions size="small" items={[{
          key: "last", label: "最近成功同步", children: formatSourceTime(history.data?.last_complete_read_at),
        }]} />
        <Table rowKey="id" size="small" loading={history.loading} dataSource={history.data?.items ?? []} scroll={{ x: 840 }}
          pagination={{ current: historyPage, total: history.data?.total ?? 0, pageSize: 10, onChange: setHistoryPage }}
          columns={[
            {
              title: "同步方式",
              dataIndex: "kind",
              width: 190,
              render: (_, row) => {
                const summary = formatSyncConditions(row);
                return (
                  <Space orientation="vertical" size={0}>
                    <span>{kindLabels[row.kind]}</span>
                    {summary && <Typography.Text type="secondary" style={{ fontSize: 12 }}>{summary}</Typography.Text>}
                  </Space>
                );
              },
            },
            {
              title: "涉及候选人",
              key: "candidate_names",
              render: (_, row) => formatSyncedCandidates(row),
            },
            {
              title: "同步人",
              dataIndex: "requester_name",
              width: 88,
              render: (value, row) => value || (row.kind === "regular" ? "系统定时" : "—"),
            },
            { title: "同步日期", dataIndex: "business_date", width: 104, render: value => <span style={{ whiteSpace: "nowrap" }}>{value}</span> },
            { title: "状态", dataIndex: "state", width: 124, render: (_, row) => <span style={{ whiteSpace: "nowrap" }}>{stateLabels[row.state]}</span> },
            { title: "操作时间", dataIndex: "created_at", width: 140, render: value => <span style={{ whiteSpace: "nowrap" }}>{formatSourceTime(value)}</span> },
            { title: "操作", key: "detail", width: 84, render: (_, row) => <Button type="link" style={{ padding: 0 }} onClick={() => openJob(row.id)}>查看结果</Button> },
          ]} />
      </>}
      {permissions.view && jobId && <Space wrap>
        <Button onClick={() => { setJobId(undefined); setAccepted(false); reloadHistory(); }}>返回同步记录</Button>
        <Button onClick={reloadJob}>刷新进度</Button>
        {job.data?.can_retry && <Button loading={mutation.pending} onClick={() => job.data && retry(job.data)}>重试此次同步</Button>}
      </Space>}
      {permissions.view && jobId && job.data?.id === jobId && <>
        <Descriptions size="small" items={[
          { key: "kind", label: "同步方式", children: kindLabels[job.data.kind] },
          ...(formatSyncConditions(job.data)
            ? [{ key: "conditions", label: "同步条件", children: formatSyncConditions(job.data) }]
            : []),
          { key: "requester", label: "同步人", children: job.data.requester_name || "系统定时" },
          { key: "date", label: "同步日期", children: job.data.business_date },
          { key: "state", label: "同步状态", children: <Tag>{stateLabels[job.data.state]}</Tag> },
          { key: "read", label: "读取进度", children: job.data.read_complete ? "已读完" : "读取中" },
          { key: "count", label: "本次处理人数", children: job.data.total },
        ]} />
        {job.data.error_code && <Alert type="warning" title={candidateIssue(job.data.error_code)} />}
        <Table rowKey="record_id" size="small" loading={job.loading && !job.data} dataSource={job.data.results} scroll={{ x: 640 }}
          pagination={{ current: resultPage, total: job.data.total, pageSize: 10, onChange: setResultPage }}
          columns={[
            {
              title: "候选人",
              key: "candidate",
              render: (_, row) => {
                const meta = [row.recruitment_number, row.arrival_date].filter(Boolean).join(" · ");
                return (
                  <Space orientation="vertical" size={0}>
                    <span>{row.name || "姓名待核对"}</span>
                    {meta && <Typography.Text type="secondary" style={{ fontSize: 12 }}>{meta}</Typography.Text>}
                  </Space>
                );
              },
            },
            { title: "同步结果", dataIndex: "outcome", render: value => outcomeLabels[value] ?? "处理中" },
            { title: "待处理事项", dataIndex: "issue", render: value => value ? candidateIssue(value) : "无" },
          ]} />
      </>}
    </Space>
  </Modal>;
}
