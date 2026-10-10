import { useCallback, useState } from "react";
import { Alert, Button, Form, Input, Modal, Select, Space, Table } from "antd";
import { api, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";

type AssignmentProps = {
  person: { id: number; name: string };
  canHistory: boolean;
  canChange: boolean;
  onChanged?: () => void;
  onDenied?: (error: Error) => void;
};

export function AssignmentButton(props: AssignmentProps) {
  const [open, setOpen] = useState(false);
  return <><Button onClick={() => setOpen(true)}>任职管理</Button>{open && <AssignmentDialog {...props} onClose={() => setOpen(false)} />}</>;
}

function AssignmentDialog({ person, canHistory, canChange, onChanged, onDenied, onClose }: AssignmentProps & { onClose: () => void }) {
  const [form] = Form.useForm<Schema["AssignmentInput"]>();
  const [departmentId, setDepartmentId] = useState<number>();
  const options = useResource(useCallback((signal: AbortSignal) => canChange ? api.assignmentOptions(signal, departmentId) : Promise.resolve(null), [canChange, departmentId]));
  const history = useResource(useCallback((signal: AbortSignal) => canHistory ? api.assignmentHistory(person.id, signal) : Promise.resolve(null), [canHistory, person.id]));
  const mutation = useMutation((error) => { onClose(); onDenied?.(error); });
  const mapped = (items: Schema["MinimalOption"][]) => items.map((item) => ({ value: item.id, label: item.name }));
  return <Modal title={`${person.name} · 任职管理`} open footer={null} width={760} onCancel={onClose} destroyOnHidden>
    {canChange && (options.error ? <ResourceState error={options.error} reload={options.reload} /> : <Form form={form} layout="vertical" initialValues={{ position_id: null, manager_id: null, reason: "" }}
      onFinish={(values) => void mutation.run(() => api.changeAssignment(person.id, values), () => { onClose(); onChanged?.(); })}>
      <Form.Item name="organization_id" label="部门" rules={[{ required: true, message: "请选择部门" }]}>
        <Select loading={options.loading} options={mapped(options.data?.departments ?? [])} onChange={(value: number) => { setDepartmentId(value); form.setFieldValue("position_id", null); }} />
      </Form.Item>
      <Form.Item name="position_id" label="职位"><Select loading={options.loading} disabled={!departmentId} allowClear options={mapped(options.data?.positions ?? [])} /></Form.Item>
      <Form.Item name="manager_id" label="主管"><Select allowClear showSearch optionFilterProp="label" options={mapped((options.data?.managers ?? []).filter((item) => item.id !== person.id))} /></Form.Item>
      <Form.Item name="reason" label="变更原因" rules={[{ required: true, whitespace: true, message: "请填写变更原因" }]}><Input.TextArea maxLength={500} showCount /></Form.Item>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Space><Button type="primary" htmlType="submit" disabled={options.loading} loading={mutation.pending}>保存任职</Button><Button onClick={onClose}>关闭</Button></Space>
    </Form>)}
    {canHistory && (!history.data ? <ResourceState error={history.error} reload={history.reload} /> : <Table rowKey="assignment_id" style={{ marginTop: 24 }} dataSource={history.data.items} pagination={false} scroll={{ x: 650 }}
      columns={[{ title: "生效日期", dataIndex: "effective_from" }, { title: "结束日期", dataIndex: "effective_to", render: (value: string | null) => value ?? "当前" },
        { title: "部门", dataIndex: "organization_name" }, { title: "职位", dataIndex: "position_name" }, { title: "主管", dataIndex: "manager_name" }, { title: "原因", dataIndex: "change_reason" }]} />)}
  </Modal>;
}
