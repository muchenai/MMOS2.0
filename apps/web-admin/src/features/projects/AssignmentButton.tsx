import { formatAssignmentEndDate } from "../../shared/presentation/dateTime";
import { createUuid } from "../../shared/api/idempotencyKey";
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal, Select, Space, Table } from "antd";
import { api, ApiError, type Schema } from "./api";
import { AssignmentImpact } from "./AssignmentImpact";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";

type AssignmentProps = {
  person: { id: number; name: string };
  canHistory: boolean;
  canChange: boolean;
  onChanged?: () => void;
  onDenied?: (error: Error) => void;
};
type Values = Pick<Schema["CompanyAssignmentInput"], "department_id" | "position_id" | "manager_id" | "reason">;
type Prepared = { command: Schema["CompanyAssignmentInput"]; impact: Schema["CompanyAssignmentPreview"] };

export function AssignmentButton(props: AssignmentProps) {
  const [open, setOpen] = useState(false);
  return <><Button onClick={() => setOpen(true)}>任职管理</Button>{open && <AssignmentDialog {...props} onClose={() => setOpen(false)} />}</>;
}

function AssignmentDialog({ person, canHistory, canChange, onChanged, onDenied, onClose }: AssignmentProps & { onClose: () => void }) {
  const [form] = Form.useForm<Values>();
  const [search, setSearch] = useState("");
  const [prepared, setPrepared] = useState<Prepared>();
  const request = useRef<Schema["CompanyAssignmentInput"] | undefined>(undefined);
  const initializedVersion = useRef<number | null>(null);
  const options = useResource(useCallback((signal: AbortSignal) => canChange ? api.assignmentOptions(person.id, signal, search) : Promise.resolve(null), [canChange, person.id, search]));
  const history = useResource(useCallback((signal: AbortSignal) => canHistory ? api.assignmentHistory(person.id, signal) : Promise.resolve(null), [canHistory, person.id]));
  const mutation = useMutation((error) => { onClose(); onDenied?.(error); });
  useEffect(() => {
    const context = options.data;
    if (!context || initializedVersion.current === context.assignment_version) return;
    initializedVersion.current = context.assignment_version;
    const patch: Partial<Values> = {};
    if (context.current_department_id !== undefined && context.current_department_id !== null) {
      patch.department_id = context.current_department_id;
    }
    if (context.current_position_id !== undefined) {
      patch.position_id = context.current_position_id;
    }
    if (context.current_manager_id !== undefined) {
      patch.manager_id = context.current_manager_id;
    }
    if (Object.keys(patch).length > 0) {
      form.setFieldsValue(patch);
    }
  }, [form, options.data]);
  const clearPreview = () => { setPrepared(undefined); request.current = undefined; };
  const mapped = (items: Pick<Schema["CompanyResourceOption"], "id" | "name">[]) => items.map((item) => ({ value: item.id, label: item.name }));
  const managerLocked = Boolean(options.data?.manager_locked);
  const managerSelectOptions = (() => {
    const base = mapped((options.data?.managers ?? []).filter((item) => item.id !== person.id));
    const currentId = options.data?.current_manager_id;
    if (currentId && !base.some((item) => item.value === currentId)) {
      base.unshift({
        value: currentId,
        label: options.data?.current_manager_name || `#${currentId}`,
      });
    }
    return base;
  })();
  const preview = (values: Values) => {
    const context = options.data;
    if (!context) return;
    const resolvedManagerId = context.manager_locked
      ? (context.current_manager_id ?? values.manager_id ?? null)
      : (values.manager_id ?? null);
    // Network retries retain the same command/key; editing invalidates the preview.
    const command = request.current ?? {
      ...values, position_id: values.position_id ?? null, manager_id: resolvedManagerId,
      company_id: context.company_id, expected_version: context.assignment_version,
      idempotency_key: createUuid(),
    };
    request.current = command;
    void mutation.run(() => api.previewAssignment(person.id, command), (impact) => setPrepared({ command, impact }));
  };
  const showChangeActions = canChange && !(options.error instanceof ApiError && options.error.status === 403) && !options.error;
  return <Modal
    title={`${person.name} · 任职管理`}
    open
    width={1080}
    centered
    onCancel={onClose}
    destroyOnHidden
    styles={{ body: { maxHeight: "calc(100vh - 220px)", overflowY: "auto", paddingRight: 8 } }}
    closable={!mutation.pending}
    keyboard={!mutation.pending}
    mask={{ closable: !mutation.pending }}
    footer={
      <Space wrap>
        <Button disabled={mutation.pending} onClick={onClose}>关闭</Button>
        {showChangeActions && (!prepared ? (
          <Button type="primary" disabled={options.loading || !options.data} loading={mutation.pending} onClick={() => form.submit()}>
            预览变更影响
          </Button>
        ) : (
          <Button type="primary" loading={mutation.pending} disabled={options.loading} onClick={() => void mutation.run(
            () => api.changeAssignment(person.id, { ...prepared.command, preview_token: prepared.impact.preview_token }),
            () => { onClose(); onChanged?.(); },
          )}>
            确认变更
          </Button>
        ))}
      </Space>
    }
  >
    {canChange && (options.error instanceof ApiError && options.error.status === 403
      ? <Alert type="info" showIcon title="当前账号无法调整该人员的任职。" />
      : options.error ? <ResourceState error={options.error} reload={options.reload} /> : <Form form={form} layout="vertical" disabled={mutation.pending}
      initialValues={{ position_id: null, manager_id: null, reason: "" }} onValuesChange={clearPreview} onFinish={preview}>
      <Form.Item label="公司"><span>{options.data?.company_name ?? "正在读取公司归属"}</span></Form.Item>
      <Form.Item label="搜索部门、职位或主管" extra="每类最多显示 100 个候选，可按名称或编号搜索。">
        <Input.Search allowClear maxLength={128} placeholder="输入名称或编号搜索" onSearch={(value) => { clearPreview(); setSearch(value); }} />
      </Form.Item>
      <Form.Item name="department_id" label="部门" rules={[{ required: true, message: "请选择部门" }]}>
        <Select showSearch optionFilterProp="label" placeholder="请选择部门" loading={options.loading} options={mapped(options.data?.departments ?? [])} />
      </Form.Item>
      <Form.Item name="position_id" label="职位"><Select loading={options.loading} showSearch optionFilterProp="label" allowClear placeholder="选填，请选择职位" options={mapped(options.data?.positions ?? [])} /></Form.Item>
      <Form.Item
        name="manager_id"
        label="主管"
        extra={
          managerLocked
            ? (options.data?.manager_lock_reason ||
                "该人员归属由项目调配管理，请通过项目人员调配变更所属PM。")
            : undefined
        }
      >
        <Select
          allowClear={!managerLocked}
          disabled={managerLocked}
          showSearch
          optionFilterProp="label"
          placeholder="选填，请选择主管"
          options={managerSelectOptions}
        />
      </Form.Item>
      <Form.Item name="reason" label="变更原因" rules={[{ required: true, whitespace: true, message: "请填写变更原因" }]}><Input.TextArea maxLength={1000} autoSize={{ minRows: 2, maxRows: 5 }} showCount placeholder="请说明本次任职调整原因，最多 1000 字" /></Form.Item>
      {prepared && <AssignmentImpact impact={prepared.impact} />}
      {mutation.error && <Alert type="error" title={mutation.error.message} description="未确认成功。版本或预览已失效时，请关闭窗口重新读取；网络失败可使用原请求重试。" />}
    </Form>)}
    {canHistory && (!history.data ? <ResourceState error={history.error} reload={history.reload} /> : <Table rowKey="assignment_id" style={{ marginTop: 24 }} dataSource={history.data.items} pagination={false} scroll={{ x: "max-content" }}
      columns={[
        { title: "生效日期", dataIndex: "effective_from", width: 104, onCell: () => ({ style: { whiteSpace: "nowrap" } }), render: (value: string | null | undefined) => <span style={{ whiteSpace: "nowrap" }}>{value || "—"}</span> },
        { title: "结束日期", dataIndex: "effective_to", width: 104, onCell: () => ({ style: { whiteSpace: "nowrap" } }), render: (value: string | null | undefined) => <span style={{ whiteSpace: "nowrap" }}>{formatAssignmentEndDate(value ?? null)}</span> },
        { title: "公司", dataIndex: "company_name_snapshot", width: 136, ellipsis: true, render: snapshot },
        { title: "部门", dataIndex: "department_name_snapshot", width: 108, ellipsis: true, render: snapshot },
        { title: "职位", dataIndex: "position_name_snapshot", width: 108, ellipsis: true, render: snapshot },
        { title: "主管", dataIndex: "manager_name_snapshot", width: 100, ellipsis: true, onCell: () => ({ style: { whiteSpace: "nowrap" } }), render: snapshot },
        { title: "变更来源", dataIndex: "change_source", width: 112, render: formatChangeSource },
        { title: "原因", dataIndex: "change_reason", width: 188, render: (value: string | null | undefined) => <span style={{ whiteSpace: "normal", wordBreak: "break-word" }}>{value || "—"}</span> },
      ]} />)}
  </Modal>;
}

const CHANGE_SOURCE_LABELS: Record<string, string> = {
  SCHEDULE_TRANSFER_SYNC: "正式换项联动",
  SCHEDULE_REST_EXTRACT_SYNC: "调休提取联动",
  SCHEDULE_TRANSFER_BACKFILL_SYNC: "历史换项补办",
  SCHEDULE_BASELINE_RECONCILE: "上线基线对齐",
  HR_ASSIGNMENT_CHANGE: "人事任职调整",
};
const formatChangeSource = (value: string | null | undefined) =>
  value ? (CHANGE_SOURCE_LABELS[value] ?? value) : "—";
const snapshot = (value: string | null) => value ?? "历史未采集";
