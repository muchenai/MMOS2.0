import { useCallback, useEffect, useState } from "react";
import { Alert, Button, DatePicker, Descriptions, Form, Input, Modal, Space, Table, Tag } from "antd";
import type { Dayjs } from "dayjs";
import { EntityListPage } from "@mmos/ui";
import { erpApi } from "../../shared/api/client";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { ApiError, result, type Schema } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { useClampPage, usePersistedState } from "../../shared/navigation/usePersistedState";

const base = "/api/v1/integrations/feishu/outing-approvals";
const labels: Record<string, string> = {
  PENDING: "审批中", APPROVED: "已通过", REJECTED: "已驳回", CANCELED: "已撤销",
  REVERTED: "已撤销", DELETED: "已删除", READ: "已读取", NOT_READ: "待读取",
  FAILED: "读取失败", LOCAL_RECORDED: "已记录本地试提交", LOCAL_FAILED: "本地试提交失败",
};
const localMessages = {
  DISABLED: "",
  NOT_CONFIGURED: "本地试提交配置缺失。",
  IDENTITY_REQUIRED: "本地试提交需要核对当前账号的人事和飞书身份绑定。",
  READY: "试提交仅保存到本地。飞书不会收到申请或生成审批待办。",
};
const feishuReadinessMessages: Record<Schema["OutingPage"]["feishu_readiness"], string> = {
  READY: "HR 飞书应用和审批同步配置已就绪。",
  PROFILE_NOT_HR: "当前后端仍使用旧审批应用配置，请切换到 HR 飞书应用。",
  APP_NOT_CONFIGURED: "HR 飞书应用凭据尚未配置。",
  TENANT_NOT_CONFIGURED: "飞书租户范围未配置或不唯一。",
  SYNC_CONFIG_NOT_READY: "HR 飞书同步配置尚未启用或公司范围待核对。",
};
const stamp = (value: string | null) => value ? formatDateTime(value) : "—";

function Source({ value }: { value: Schema["OutingRecord"]["source"] }) {
  return value === "LOCAL_TEST" ? <Tag color="blue">测试 · 本地</Tag> : <Tag>飞书</Tag>;
}

function OutingDetail({ id, onClose, onChanged, onDenied }: { id: number; onClose: () => void; onChanged: () => void; onDenied: (error: Error) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET(
    "/api/v1/integrations/feishu/outing-approvals/{record_id}",
    { params: { path: { record_id: id } }, signal },
  )), [id]), { refreshOnPermissionsChanged: true });
  const action = useMutation(state.deny);
  useEffect(() => {
    if (!(state.error instanceof ApiError)) return;
    if ([401, 403].includes(state.error.status)) onDenied(state.error);
    if (state.error.status === 404) { onClose(); onChanged(); }
  }, [state.error, onClose, onChanged, onDenied]);
  const [queued, setQueued] = useState(false);
  const row = state.data;
  async function retry() {
    await action.run(() => result(erpApi.POST("/api/v1/integrations/feishu/outing-approvals/{record_id}/retry-read", {
      params: { path: { record_id: id } },
    })), () => {
      setQueued(true);
      state.reload();
      onChanged();
    });
  }
  return <Modal open title="外出申请详情" footer={null} onCancel={onClose}>
    {!row ? <ResourceState error={state.error} reload={state.reload} /> : <Space orientation="vertical" style={{ width: "100%" }}>
      {queued && <Alert type="info" showIcon title="重试已受理，请刷新查看读取结果" action={<Button onClick={() => { state.reload(); onChanged(); }}>刷新</Button>} />}
      {row.status === "FAILED" && <Alert type="warning" showIcon title="飞书详情读取失败"
        action={row.can_retry && <Button loading={action.pending} onClick={() => void retry()}>重试读取</Button>} />}
      {action.error && <Alert type="error" title={action.error.message} />}
      <Descriptions column={1} bordered size="small" items={[
        { key: "source", label: "来源", children: <Source value={row.source} /> },
        { key: "serial", label: "飞书单号", children: row.serial_number ?? "—" },
        { key: "state", label: "飞书审批状态", children: row.feishu_status ? labels[row.feishu_status] ?? row.feishu_status : "—" },
        { key: "read", label: "MMOS 记录状态", children: labels[row.status] },
        { key: "person", label: "申请人", children: row.applicant ?? "—" },
        ...(row.source === "LOCAL_TEST" ? [
          { key: "approver", label: "审批人", children: "本地试提交未分配审批人" },
        ] : []),
        ...(row.form ? [
          { key: "type", label: "外出类型", children: "因公外出" },
          { key: "start", label: "开始时间（北京时间）", children: stamp(row.form.start_at) },
          { key: "end", label: "结束时间（北京时间）", children: stamp(row.form.end_at) },
          { key: "hours", label: "时长", children: row.form.duration_hours + " 小时" },
          { key: "reason", label: "外出事由", children: <span style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{row.form.reason}</span> },
          { key: "photos", label: "外出拍照", children: row.form.image_count + " 张" },
        ] : []),
      ]} />
    </Space>}
  </Modal>;
}

type FormValues = { start: Dayjs; end: Dayjs; reason: string };
const beijingTime = (value: Dayjs) => value.format("YYYY-MM-DDTHH:mm") + ":00+08:00";

function OutingDraftModal({ mode, onClose, onRecorded, onDenied }: {
  mode: "local" | "feishu" | "official";
  onClose: () => void; onRecorded: (id: number) => void; onDenied: (error: Error) => void;
}) {
  const [form] = Form.useForm<FormValues>();
  const feishu = mode !== "local";
  const official = mode === "official";
  const [choices, setChoices] = useState<Record<string, string>>({});
  const [dirty, setDirty] = useState(false);
  const [review, setReview] = useState<{ payload: Schema["OutingSubmit"]; preview: Schema["OutingPreview"] | Schema["OfficialOutingPreview"] }>();
  const previewAction = useMutation(onDenied);
  const submitAction = useMutation(onDenied);
  const [failed, setFailed] = useState<"retryable" | "exhausted">();
  const route = review && "nodes" in review.preview ? review.preview : undefined;
  async function check(values: FormValues) {
    const draft = {
      outing_type: "BUSINESS_OUTING", unit: "HOUR", start_at: beijingTime(values.start),
      end_at: beijingTime(values.end), reason: values.reason,
    } as const;
    await previewAction.run(
      () => official
        ? result(erpApi.POST("/api/v1/integrations/feishu/outing-approvals/requests/preview", { body: { ...draft, approver_numbers: {} } }))
        : feishu
        ? result(erpApi.POST("/api/v1/integrations/feishu/outing-approvals/test-requests/preview", { body: draft }))
        : result(erpApi.POST("/api/v1/integrations/feishu/outing-approvals/preview", { body: draft })),
      preview => setReview({ payload: { ...draft, request_id: crypto.randomUUID() }, preview }),
    );
  }
  async function recheck() {
    if (!review) return;
    const { request_id, ...body } = review.payload;
    await previewAction.run(
      () => result(erpApi.POST("/api/v1/integrations/feishu/outing-approvals/requests/preview", {
        body: { ...body, approver_numbers: choices },
      })),
      preview => {
        setReview({ payload: { ...body, request_id }, preview });
        setDirty(false);
      },
    );
  }
  async function submit() {
    if (!review) return;
    if (official) {
      if (!route?.preview_token || dirty) return;
      const body = { ...review.payload, approver_numbers: choices, preview_token: route.preview_token };
      await submitAction.run(
        () => result(erpApi.POST("/api/v1/integrations/feishu/outing-approvals/requests", { body })),
        receipt => onRecorded(receipt.id),
      );
      return;
    }
    if (feishu) {
      await submitAction.run(
        () => result(erpApi.POST("/api/v1/integrations/feishu/outing-approvals/test-requests", { body: review.payload })),
        receipt => onRecorded(receipt.id),
      );
      return;
    }
    await submitAction.run(
      () => result(erpApi.POST("/api/v1/integrations/feishu/outing-approvals/local-submissions", { body: review.payload })),
      receipt => {
        if (receipt.status === "LOCAL_RECORDED") onRecorded(receipt.id);
        else setFailed(receipt.retryable ? "retryable" : "exhausted");
      },
    );
  }
  return <Modal open title={review ? "核对外出申请" : "填写外出申请"} onCancel={() => { if (!submitAction.pending) onClose(); }}
    footer={review ? [
      <Button key="edit" disabled={submitAction.pending || Boolean(failed || submitAction.error)} onClick={() => { setReview(undefined); setChoices({}); setDirty(false); }}>返回修改</Button>,
      ...(official && (route?.nodes.length ?? 0) > 0 ? [
        <Button key="route" loading={previewAction.pending} disabled={submitAction.pending ||
          route?.nodes.some(node => !choices[node.key]?.trim())} onClick={() => void recheck()}>核对审批人</Button>,
      ] : []),
      <Button key="submit" type="primary" loading={submitAction.pending} disabled={failed === "exhausted" ||
        official && (dirty || !route?.preview_token || previewAction.pending)} onClick={() => void submit()}>{feishu ? (submitAction.error ? "核对并重试原请求" : official ? "提交正式外出申请" : "提交飞书测试单") : (failed || submitAction.error ? "重试本地提交" : "确认本地试提交")}</Button>,
    ] : <Button type="primary" loading={previewAction.pending} onClick={form.submit}>下一步，核对申请</Button>}>
    <Alert type="info" showIcon title={official ? "提交后，将按公司现有规则进入正式飞书外出审批。" : feishu ? "提交后，飞书会向指定的测试审批人派发审批任务。" : localMessages.READY} />
    {review ? <Space orientation="vertical" style={{ marginTop: 16, width: "100%" }}>
      {route?.nodes.map(node => <div key={node.key}>
        <label htmlFor={node.key}>{node.name}审批人工号</label>
        <Input id={node.key} value={choices[node.key] ?? ""} maxLength={64}
          disabled={submitAction.pending} onChange={event => { setChoices(items => ({ ...items, [node.key]: event.target.value })); setDirty(true); }} />
        {!dirty && node.selected_name && <div>已核对：{node.selected_name}</div>}
      </div>)}
      {previewAction.error && <Alert type="error" title={previewAction.error.message} />}
      {failed && <Alert type="error" title="本地试提交失败" description={failed === "retryable" ? "可用同一个提交编号重试。" : "本次试提交的重试次数已用尽。"} />}
      {submitAction.error && <Alert type="error" title={submitAction.error.message} />}
      <Descriptions column={1} bordered size="small" items={[
        { key: "person", label: "申请人", children: review.preview.applicant },
        { key: "type", label: "外出类型", children: "因公外出" },
        { key: "start", label: "开始时间（北京时间）", children: stamp(review.preview.start_at) },
        { key: "end", label: "结束时间（北京时间）", children: stamp(review.preview.end_at) },
        { key: "hours", label: "预计时长", children: review.preview.duration_hours + " 小时（按半小时计）" },
        { key: "reason", label: "外出事由", children: <span style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{review.preview.reason}</span> },
      ]} />
    </Space> : <Form form={form} onFinish={values => void check(values)} layout="vertical" style={{ marginTop: 16 }}>
      {previewAction.error && <Alert type="error" title={previewAction.error.message} />}
      <Form.Item label="外出类型">因公外出（小时）</Form.Item>
      <Form.Item name="start" label="开始时间（北京时间）" rules={[{ required: true, message: "请选择开始时间" }]}>
        <DatePicker format="YYYY-MM-DD HH:mm" showTime={{ format: "HH:mm" }} />
      </Form.Item>
      <Form.Item name="end" label="结束时间（北京时间）" rules={[{ required: true, message: "请选择结束时间" }]}>
        <DatePicker format="YYYY-MM-DD HH:mm" showTime={{ format: "HH:mm" }} />
      </Form.Item>
      <Form.Item name="reason" label="外出事由" rules={[{ required: true, whitespace: true, message: "请填写外出事由" }]}>
        <Input.TextArea rows={3} maxLength={4000} />
      </Form.Item>
      <Form.Item label="外出拍照">选填。当前试提交仅验证文字和时间。</Form.Item>
    </Form>}
  </Modal>;
}

const testTransportLabels: Record<Schema["OutingTestRequest"]["state"], string> = {
  QUEUED: "MMOS 已排队", UNKNOWN: "飞书受理结果待核对", ACCEPTED: "飞书已受理", BLOCKED: "测试配置需核对", FAILED: "飞书拒绝创建",
};

function FeishuOutingPanel({ official = false }: { official?: boolean }) {
  const [draft, setDraft] = useState(false);
  const status = useResource(useCallback((signal: AbortSignal) => official
    ? result(erpApi.GET("/api/v1/integrations/feishu/outing-approvals/requests", { signal }))
    : result(erpApi.GET("/api/v1/integrations/feishu/outing-approvals/test-requests", { signal })),
  [official]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const action = useMutation(status.deny);
  useEffect(() => {
    const close = () => setDraft(false);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, close);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close);
  }, []);
  if (status.error) return <ResourceState error={status.error} reload={status.reload} errorTitle="读取飞书申请失败" />;
  if (!status.data || (!status.data.enabled && status.data.items.length === 0)) return null;
  function refresh(requestId: number) {
    const options = { params: { path: { request_id: requestId } } };
    return action.run(() => official
      ? result(erpApi.POST("/api/v1/integrations/feishu/outing-approvals/requests/{request_id}/refresh", options))
      : result(erpApi.POST("/api/v1/integrations/feishu/outing-approvals/test-requests/{request_id}/refresh", options)),
    status.reload);

  }
  return <section aria-label={official ? "我的正式飞书外出申请" : "飞书外出测试单"}><Space orientation="vertical" style={{ width: "100%" }}>
    <Space wrap>{status.data.enabled && <Button type="primary" onClick={() => setDraft(true)}>{official ? "填写正式外出申请" : "填写飞书测试单"}</Button>}
      <Button loading={status.loading} onClick={status.reload}>{official ? "刷新我的正式申请" : "刷新测试单"}</Button></Space>
    {action.error && <Alert type="error" title={action.error.message} />}
    {status.data.items.length > 0 && <Table<Schema["OutingTestRequest"]> rowKey="id" dataSource={status.data.items} pagination={false} size="small"
      columns={[
        { title: "来源", render: () => <Tag color="purple">{official ? "飞书 · 正式" : "飞书 · 测试"}</Tag> },
        { title: "飞书单号", render: (_, row) => row.serial_number ?? row.instance_code ?? "—" },
        { title: "提交状态", render: (_, row) => <Space orientation="vertical" size={0}>
          {official && row.state === "BLOCKED" ? "审批流程需重新核对" : testTransportLabels[row.state]}
          {row.state === "ACCEPTED" && row.last_error_code && <Tag color="warning">回查未完成</Tag>}
        </Space> },
        { title: "飞书审批状态", render: (_, row) => row.feishu_status ? labels[row.feishu_status] ?? row.feishu_status : "—" },
        { title: official ? "审批任务" : "测试审批节点", render: (_, row) => row.approver_seen ? (official ? "飞书已返回审批任务" : "飞书已返回指定审批任务") : "待飞书核验" },
        { title: "操作", render: (_, row) => row.can_refresh && <Button type="link" loading={action.pending} onClick={() => void refresh(row.id)}>申请回查</Button> },
      ]} />}
    {draft && status.data.enabled && <OutingDraftModal mode={official ? "official" : "feishu"} onClose={() => setDraft(false)} onDenied={status.deny}
      onRecorded={() => { setDraft(false); status.reload(); }} />}
  </Space></section>;
}

export function OutingApprovalPage() {
  const [offset, setOffset] = usePersistedState<number>("hr.approvals.OUTING_REQUEST", 0, {
    normalize: (raw, fallback) =>
      typeof raw === "number" && Number.isInteger(raw) && raw >= 0 ? raw : fallback,
  });
  const [draftOpen, setDraftOpen] = useState(false);
  const [detail, setDetail] = useState<number>();
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET(base, {
    params: { query: { offset, limit: 20 } }, signal,
  })), [offset]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const handleClampPage = useCallback((nextPage: number) => {
    const nextOffset = (nextPage - 1) * 20;
    setOffset(prev => (prev === nextOffset ? prev : nextOffset));
  }, [setOffset]);
  useClampPage(state.data?.count, Math.floor(offset / 20) + 1, 20, handleClampPage);
  const sync = useMutation(state.deny);
  useEffect(() => {
    const close = () => { setDraftOpen(false); setDetail(undefined); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, close);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close);
  }, []);
  return <EntityListPage title="外出申请" description="可查看审批记录">
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Space orientation="vertical" style={{ width: "100%" }}>
      <Space wrap>
        <Button onClick={state.reload}>刷新记录</Button>
        <Button loading={sync.pending} onClick={() => void sync.run(
          () => result(erpApi.POST('/api/v1/integrations/feishu/outing-approvals/sync', {})),
          () => { state.reload(); },
        )}>同步飞书记录</Button>
        {state.data.local_status === "READY" && <Button type="primary" onClick={() => setDraftOpen(true)}>填写外出申请</Button>}
      </Space>
      {sync.error && <Alert type="error" showIcon title={sync.error.message} />}
      {!state.data.feishu_configured && <Alert type="warning" showIcon title="飞书外出审批读取未配置" description={feishuReadinessMessages[state.data.feishu_readiness]} />}
      {state.data.feishu_configured && !state.data.observation_enabled && <Alert type="info" showIcon title="飞书审批事件监听尚未启用" description="页面可以读取已保存记录，审批状态由受控刷新补偿。" />}
      {state.data.feishu_pending_reads && <Alert type="info" showIcon title="有飞书外出审批等待读取" />}
      {state.data.local_status !== "DISABLED" && (
        <Alert type="info" showIcon title={localMessages[state.data.local_status]} />
      )}
      <FeishuOutingPanel official />
      <FeishuOutingPanel />
      <Table<Schema["OutingRecord"]> rowKey="id" dataSource={state.data.items} scroll={{ x: 900 }}
        locale={{ emptyText: state.data.feishu_configured ? "暂无已读取且在当前权限范围内的外出记录" : "暂无本地测试记录" }}
        pagination={{ current: 1 + offset / 20, total: state.data.count, pageSize: 20, showSizeChanger: false, onChange: page => setOffset((page - 1) * 20) }}
        columns={[
          { title: "来源", render: (_, row) => <Source value={row.source} /> },
          { title: "飞书单号", render: (_, row) => row.serial_number ?? "—" },
          { title: "申请人", render: (_, row) => row.applicant ?? "—" },
          { title: "开始时间", render: (_, row) => stamp(row.start_at) },
          { title: "结束时间", render: (_, row) => stamp(row.end_at) },
          { title: "时长（小时）", render: (_, row) => row.duration_hours ?? "—" },
          { title: "飞书审批状态", render: (_, row) => row.feishu_status ? labels[row.feishu_status] ?? row.feishu_status : "—" },
          { title: "MMOS 记录状态", render: (_, row) => labels[row.status] },
          { title: "操作", render: (_, row) => <Button type="link" onClick={() => setDetail(row.id)}>查看详情</Button> },
        ]} />
      {draftOpen && <OutingDraftModal mode="local" onClose={() => setDraftOpen(false)} onDenied={state.deny}
        onRecorded={id => { setDraftOpen(false); setOffset(0); state.reload(); setDetail(id); }} />}
      {detail !== undefined && <OutingDetail key={detail} id={detail} onClose={() => setDetail(undefined)} onChanged={state.reload} onDenied={state.deny} />}
    </Space>}
  </EntityListPage>;
}
