import { formatAssignmentEndDate } from "../../shared/presentation/dateTime";
import { createUuid } from "../../shared/api/idempotencyKey";
import { useCallback, useRef, useState } from "react";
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
  const options = useResource(useCallback((signal: AbortSignal) => canChange ? api.assignmentOptions(person.id, signal, search) : Promise.resolve(null), [canChange, person.id, search]));
  const history = useResource(useCallback((signal: AbortSignal) => canHistory ? api.assignmentHistory(person.id, signal) : Promise.resolve(null), [canHistory, person.id]));
  const mutation = useMutation((error) => { onClose(); onDenied?.(error); });
  const clearPreview = () => { setPrepared(undefined); request.current = undefined; };
  const mapped = (items: Pick<Schema["CompanyResourceOption"], "id" | "name">[]) => items.map((item) => ({ value: item.id, label: item.name }));
  const preview = (values: Values) => {
    const context = options.data;
    if (!context) return;
    // Network retries retain the same command/key; editing invalidates the preview.
    const command = request.current ?? {
      ...values, position_id: values.position_id ?? null, manager_id: values.manager_id ?? null,
      company_id: context.company_id, expected_version: context.assignment_version,
      idempotency_key: createUuid(),
    };
    request.current = command;
    void mutation.run(() => api.previewAssignment(person.id, command), (impact) => setPrepared({ command, impact }));
  };
  return <Modal title={`${person.name} · 任职管理`} open footer={null} width={980} centered onCancel={onClose} destroyOnHidden
    styles={{ body: { maxHeight: "75vh", overflowY: "auto", paddingRight: 8 } }}
    closable={!mutation.pending} keyboard={!mutation.pending} mask={{ closable: !mutation.pending }}>
    {canChange && (options.error instanceof ApiError && options.error.status === 403
      ? <Alert type="info" showIcon title="当前账号无法调整该人员的任职。" />
      : options.error ? <ResourceState error={options.error} reload={options.reload} /> : <Form form={form} layout="vertical" disabled={mutation.pending}
      initialValues={{ position_id: null, manager_id: null, reason: "" }} onValuesChange={clearPreview} onFinish={preview}>
      <Form.Item label="公司"><span>{options.data?.company_name ?? "正在读取公司归属"}</span></Form.Item>
      <Form.Item label="搜索部门、职位或主管" extra="每类最多显示 100 个候选，可按名称或编号搜索。">
        <Input.Search allowClear maxLength={128} onSearch={(value) => { clearPreview(); setSearch(value); }} />
      </Form.Item>
      <Form.Item name="department_id" label="部门" rules={[{ required: true, message: "请选择部门" }]}>
        <Select showSearch optionFilterProp="label" loading={options.loading} options={mapped(options.data?.departments ?? [])} />
      </Form.Item>
      <Form.Item name="position_id" label="职位"><Select loading={options.loading} showSearch optionFilterProp="label" allowClear options={mapped(options.data?.positions ?? [])} /></Form.Item>
      <Form.Item name="manager_id" label="主管"><Select allowClear showSearch optionFilterProp="label" options={mapped((options.data?.managers ?? []).filter((item) => item.id !== person.id))} /></Form.Item>
      <Form.Item name="reason" label="变更原因" rules={[{ required: true, whitespace: true, message: "请填写变更原因" }]}><Input.TextArea maxLength={1000} autoSize={{ minRows: 2, maxRows: 5 }} showCount /></Form.Item>
      {prepared && <AssignmentImpact impact={prepared.impact} />}
      {mutation.error && <Alert type="error" title={mutation.error.message} description="未确认成功。版本或预览已失效时，请关闭窗口重新读取；网络失败可使用原请求重试。" />}
      <Space style={{ marginTop: 16 }} wrap>
        {!prepared ? <Button type="primary" htmlType="submit" disabled={options.loading || !options.data} loading={mutation.pending}>预览变更影响</Button> :
          <Button type="primary" loading={mutation.pending} disabled={options.loading} onClick={() => void mutation.run(
            () => api.changeAssignment(person.id, { ...prepared.command, preview_token: prepared.impact.preview_token }),
            () => { onClose(); onChanged?.(); },
          )}>确认变更</Button>}
        <Button disabled={mutation.pending} onClick={onClose}>关闭</Button>
      </Space>
    </Form>)}
    {canHistory && (!history.data ? <ResourceState error={history.error} reload={history.reload} /> : <Table rowKey="assignment_id" style={{ marginTop: 24 }} dataSource={history.data.items} pagination={false} scroll={{ x: 880 }}
      columns={[
        { title: "生效日期", dataIndex: "effective_from", width: 104 },
        { title: "结束日期", dataIndex: "effective_to", width: 104, render: formatAssignmentEndDate },
        { title: "公司", dataIndex: "company_name_snapshot", width: 136, ellipsis: true, render: snapshot },
        { title: "部门", dataIndex: "department_name_snapshot", width: 112, ellipsis: true, render: snapshot },
        { title: "职位", dataIndex: "position_name_snapshot", width: 112, ellipsis: true, render: snapshot },
        { title: "主管", dataIndex: "manager_name_snapshot", width: 92, ellipsis: true, render: snapshot },
        { title: "原因", dataIndex: "change_reason", width: 220, render: (value: string | null | undefined) => <span style={{ whiteSpace: "normal", wordBreak: "break-word" }}>{value || "—"}</span> },
      ]} />)}
  </Modal>;
}

const snapshot = (value: string | null) => value ?? "历史未采集";
