import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, DatePicker, Descriptions, Form, Input, Modal, Space, Table, Tag } from "antd";
import type { Dayjs } from "dayjs";
import { useMutation, useResource } from "../projects/useResource";
import { hrApi, type CandidateSyncInput, type CandidateSyncJob } from "./api";
import { candidateIssue, formatSourceTime } from "./candidateSourceLabels";

export type CandidateSyncPermissions = { view: boolean; sync: boolean; supplement: boolean };
type SyncFormValues = { name?: string; arrival?: [Dayjs | null, Dayjs | null] | null };
const kindLabels = { regular: "常规新增", refresh: "已知记录刷新", supplement: "人事补采", arrival: "到岗区间同步" };
const stateLabels = { PENDING: "待执行", RUNNING: "处理中", PARTIAL: "部分完成", FAILED: "失败", SUCCEEDED: "完成" };
const outcomeLabels: Record<string, string> = {
  created: "新增", updated: "已更新", unchanged: "保留最新记录", external: "外部分流待处理", review: "待核对",
};
const inProgress = (state: string | undefined) => state === "PENDING" || state === "RUNNING";
const requestKey = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("");

export function CandidateSyncDialog({ permissions, close, refreshCandidates }: {
  permissions: CandidateSyncPermissions;
  close: () => void;
  refreshCandidates: () => void;
}) {
  const [jobId, setJobId] = useState<string>();
  const [resultPage, setResultPage] = useState(1);
  const [historyPage, setHistoryPage] = useState(1);
  const [accepted, setAccepted] = useState(false);
  const [error, setError] = useState("");
  const keys = useRef(new Map<string, string>());
  const loadHistory = useCallback((signal: AbortSignal) => permissions.view
    ? hrApi.candidateSyncJobs(historyPage, signal)
    : Promise.resolve(undefined), [permissions.view, historyPage]);
  const loadJob = useCallback((signal: AbortSignal) => jobId && permissions.view
    ? hrApi.candidateSyncJob(jobId, resultPage, signal)
    : Promise.resolve(undefined), [jobId, resultPage, permissions.view]);
  const history = useResource(loadHistory, { refreshOnPermissionsChanged: true });
  const job = useResource(loadJob, { refreshOnPermissionsChanged: true });
  const mutation = useMutation();
  const { reload: reloadHistory } = history;
  const { reload: reloadJob } = job;
  const state = job.data?.state;
  const completeJobId = job.data?.id;
  useEffect(() => {
    if (!inProgress(state)) return;
    const timeout = window.setTimeout(reloadJob, 3000);
    return () => window.clearTimeout(timeout);
  }, [state, job.data, reloadJob]);
  useEffect(() => {
    if (completeJobId && state && !inProgress(state)) {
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
    setJobId(id);
    setResultPage(1);
    reloadJob();
  }

  function submit(data: Omit<CandidateSyncInput, "request_key">) {
    setError("");
    const identity = JSON.stringify(data);
    void mutation.run(() => hrApi.requestCandidateSync({ ...data, request_key: keyFor(identity) }), receipt => {
      keys.current.delete(identity);
      setAccepted(true);
      openJob(receipt.id);
      reloadHistory();
    });
  }

  function submitUnified({ name, arrival }: SyncFormValues) {
    const normalized = name?.trim();
    const start = arrival?.[0];
    const end = arrival?.[1];
    if ((start && !end) || (!start && end)) {
      setError("请选择完整的人员到岗日期区间。");
      return;
    }
    if (permissions.supplement && normalized) {
      submit({
        kind: "supplement",
        name: normalized,
        arrival_from: start?.format("YYYY-MM-DD"),
        arrival_through: end?.format("YYYY-MM-DD"),
      });
      return;
    }
    if (permissions.sync) {
      if (!start || !end) {
        setError(
          permissions.supplement
            ? "请填写姓名或选择完整的人员到岗日期区间。"
            : "请选择完整的人员到岗日期区间。",
        );
        return;
      }
      submit({
        kind: "arrival",
        arrival_from: start.format("YYYY-MM-DD"),
        arrival_through: end.format("YYYY-MM-DD"),
      });
      return;
    }
    if (!start || !end) {
      setError("请填写姓名或完整的人员到岗日期区间。");
      return;
    }
    submit({
      kind: "supplement",
      arrival_from: start.format("YYYY-MM-DD"),
      arrival_through: end.format("YYYY-MM-DD"),
    });
  }

  function retry(current: CandidateSyncJob) {
    const identity = `retry:${current.id}`;
    void mutation.run(() => hrApi.retryCandidateSync(current.id, keyFor(identity)), receipt => {
      keys.current.delete(identity);
      setAccepted(true);
      openJob(receipt.id);
    });
  }

  return <Modal open width={860} title="正式候选同步任务" footer={null} onCancel={close}>
    <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
      {(error || mutation.error || job.error || history.error) && <Alert type="error"
        title={error || mutation.error?.message || job.error?.message || history.error?.message} />}
      {accepted && (!state || inProgress(state)) && <Alert type="info" title="任务已受理，正在等待处理结果" />}
      {(permissions.sync || permissions.supplement) && <Form<SyncFormValues> layout="inline" onFinish={submitUnified}>
        {permissions.supplement && <Form.Item name="name" label="姓名"><Input placeholder="姓名或关键字" maxLength={128} allowClear /></Form.Item>}
        <Form.Item name="arrival" label="人员到岗日期"><DatePicker.RangePicker allowEmpty={[true, true]} /></Form.Item>
        <Space wrap>
          <Button type="primary" htmlType="submit" loading={mutation.pending}>
            {permissions.sync && permissions.supplement ? "同步 / 补采" : permissions.sync ? "手动同步" : "提交补采"}
          </Button>
          {permissions.sync && <Button disabled={mutation.pending} onClick={() => submit({ kind: "refresh" })}>刷新已知记录</Button>}
        </Space>
      </Form>}
      {permissions.view && !jobId && <>
        <Descriptions size="small" items={[{
          key: "last", label: "最近完整读取", children: formatSourceTime(history.data?.last_complete_read_at),
        }]} />
        <Table rowKey="id" size="small" loading={history.loading} dataSource={history.data?.items ?? []}
          pagination={{ current: historyPage, total: history.data?.total ?? 0, pageSize: 10, onChange: setHistoryPage }}
          columns={[
            { title: "任务", dataIndex: "kind", render: (_, row) => kindLabels[row.kind] },
            { title: "业务日期", dataIndex: "business_date" },
            { title: "状态", dataIndex: "state", render: (_, row) => stateLabels[row.state] },
            { title: "提交时间", dataIndex: "created_at", render: formatSourceTime },
            { title: "操作", key: "detail", render: (_, row) => <Button type="link" onClick={() => openJob(row.id)}>查看结果</Button> },
          ]} />
      </>}
      {permissions.view && jobId && <Space wrap>
        <Button onClick={() => { setJobId(undefined); setAccepted(false); reloadHistory(); }}>返回任务列表</Button>
        <Button onClick={reloadJob}>刷新任务</Button>
        {job.data?.can_retry && <Button loading={mutation.pending} onClick={() => job.data && retry(job.data)}>重试此任务</Button>}
      </Space>}
      {permissions.view && jobId && job.data?.id === jobId && <>
        <Descriptions size="small" items={[
          { key: "kind", label: "任务", children: kindLabels[job.data.kind] },
          { key: "date", label: "批次业务日", children: job.data.business_date },
          { key: "state", label: "处理状态", children: <Tag>{stateLabels[job.data.state]}</Tag> },
          { key: "read", label: "来源分页", children: job.data.read_complete ? "已读齐" : "尚未读齐" },
          { key: "count", label: "结果记录", children: job.data.total },
          { key: "version", label: "映射版本", children: job.data.mapping_version },
        ]} />
        {job.data.error_code && <Alert type="warning" title={candidateIssue(job.data.error_code)} />}
        <Table rowKey="record_id" size="small" loading={job.loading} dataSource={job.data.results}
          pagination={{ current: resultPage, total: job.data.total, pageSize: 10, onChange: setResultPage }}
          columns={[
            { title: "来源记录", dataIndex: "record_id" },
            { title: "结果", dataIndex: "outcome", render: value => outcomeLabels[value] ?? "处理中" },
            { title: "异常", dataIndex: "issue", render: value => value ? candidateIssue(value) : "—" },
          ]} />
      </>}
    </Space>
  </Modal>;
}
