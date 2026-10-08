import { useCallback, useState } from "react";
import { Alert, Button, Form, Input, Modal, Pagination, Table, Tag } from "antd";
import type { Schema } from "../projects/api";
import { useMutation, useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { settlementApi } from "./api";

type Row = Schema["BillingRequestOut"];

export function BillingRequests({ projectId, onDenied }: { projectId?: number; onDenied?: (error: Error) => void }) {
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Row | null>(null);
  const [form] = Form.useForm<{ reason: string }>();
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.billingRequests({ ...(projectId ? { project_id: projectId } : {}), offset: (page - 1) * 20, limit: 20 }, signal), [page, projectId]));
  const mutation = useMutation((error) => { state.deny(error); onDenied?.(error); });
  const complete = (values: { reason: string }) => {
    if (!selected) return;
    void mutation.run(() => settlementApi.completeZero(selected.id, values.reason.trim()), () => { setSelected(null); form.resetFields(); state.reload(); });
  };
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <><Button onClick={state.reload} style={{ marginBottom: 12 }}>刷新待开票事项</Button>
    <Table<Row> rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 1050 }} columns={[
      { title: "验收编号", dataIndex: "acceptance_no" },
      { title: "项目", dataIndex: "project_name" }, { title: "客户", dataIndex: "customer_name" }, { title: "PM", dataIndex: "pm_name" },
      { title: "类型", render: (_, row) => row.is_final ? "最终验收" : "阶段验收" },
      { title: "周期", render: (_, row) => `${row.period_start || "—"} 至 ${row.period_end || "—"}` },
      { title: "金额（CNY）", dataIndex: "amount" },
      { title: "审核时间", dataIndex: "approved_at", render: formatDateTime },
      { title: "截图", render: (_, row) => row.evidence_file_id ? <a href={`/api/v1/integrations/files/${row.evidence_file_id}/download`} target="_blank" rel="noreferrer">查看</a> : "—" },
      { title: "状态", render: (_, row) => <Tag>{row.status === "PENDING" ? "待处理" : row.status === "COMPLETED" ? "已处理" : row.status}</Tag> },
      { title: "操作", render: (_, row) => row.can_complete_zero ? <Button onClick={() => setSelected(row)}>确认无需开票</Button> : null },
    ]} />
    <Pagination current={page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={setPage} style={{ marginTop: 12 }} />
    <Modal title={selected ? `确认 ${selected.acceptance_no} 无需开票` : "确认无需开票"} open={selected != null} destroyOnHidden confirmLoading={mutation.pending} onCancel={() => !mutation.pending && setSelected(null)} onOk={() => form.submit()}>
      {mutation.error && <Alert showIcon type="error" title={mutation.error.message} />}
      <Form form={form} layout="vertical" onFinish={complete}><Form.Item name="reason" label="处理原因" rules={[{ required: true, whitespace: true, message: "请填写处理原因" }]}><Input.TextArea maxLength={1000} rows={3} /></Form.Item></Form>
    </Modal>
  </>;
}
