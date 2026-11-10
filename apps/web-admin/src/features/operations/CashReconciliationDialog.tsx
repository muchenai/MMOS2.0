import { useCallback, useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal, Pagination, Spin, Tag, Typography } from "antd";
import { DateInput } from "@mmos/ui";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { canReadField } from "../../shared/finance/fieldAccess";
import { financeTable } from "../../shared/finance/FinanceTable";
import { formatDateTime } from "../../shared/presentation/dateTime";
import type { Schema } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { cashAdjustmentsApi } from "./cashAdjustmentsApi";
import { cashCents } from "./cashMoney";
import { useCashResource } from "./useCashResource";

const Table = financeTable("cash_balance");
export function CashReconciliationDialog({ canCreate, canViewHistory = true, onClose, onChanged }: { canCreate: boolean; canViewHistory?: boolean; onClose: () => void; onChanged: () => void }) {
  const [form] = Form.useForm<Schema["CashReconciliationInput"]>();
  const [saved, setSaved] = useState<Schema["CashReconciliationOut"]>();
  const [revision, setRevision] = useState(0);
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  const mutation = useMutation(onClose);
  return <Modal title="公司余额核对" open centered width={1000} onCancel={() => { if (!mutation.pending) onClose(); }} footer={<Button onClick={onClose} disabled={mutation.pending}>关闭</Button>} styles={{ body: { maxHeight: "70vh", overflowY: "auto" } }}>
    {canCreate && <Form form={form} layout="vertical" disabled={mutation.pending} onFinish={values => {
      const content = JSON.stringify(values);
      if (attempt.current?.content !== content) attempt.current = { content, key: createIdempotencyKey() };
      void mutation.run(() => cashAdjustmentsApi.reconcile({ ...values, idempotency_key: attempt.current!.key }), row => { setSaved(row); setRevision(value => value + 1); onChanged(); });
    }}>
      <Typography.Paragraph type="secondary">核对所选日期结束时的公司实际资金总额。差额仅记录，不自动生成收支。</Typography.Paragraph>
      <Form.Item name="as_of_date" label="核对日期" rules={[{ required: true }]}><DateInput /></Form.Item>
      <Form.Item name="actual_balance" label="实际汇总余额（元）" rules={[{ required: true }, { validator: async (_, value) => { if (cashCents(typeof value === "string" && value.startsWith("-") ? value.slice(1) : value) === null) throw new Error("请输入金额，最多两位小数"); } }]}><Input inputMode="decimal" /></Form.Item>
      <Form.Item name="reason" label="核对说明" rules={[{ required: true, whitespace: true }]}><Input maxLength={1000} /></Form.Item>
      <Form.Item name="evidence_reference" label="核对依据" rules={[{ required: true, whitespace: true }]}><Input.TextArea rows={2} maxLength={1000} /></Form.Item>
      <Button type="primary" htmlType="submit" aria-label="保存核对记录" loading={mutation.pending}>保存核对记录</Button>
    </Form>}
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} style={{ marginTop: 12 }} />}
    {saved && canReadField(saved.field_access, "difference") && <Alert type={saved.difference === "0.00" ? "success" : "warning"} showIcon title={`核对差额 ${saved.difference ?? "待核对"} 元；未生成资金调整`} style={{ marginTop: 16 }} />}
    {canViewHistory && <><Typography.Title level={5}>余额核对记录</Typography.Title><ReconciliationHistory revision={revision} /></>}
  </Modal>;
}

function ReconciliationHistory({ revision }: { revision: number }) {
  const [page, setPage] = useState(1);
  const state = useCashResource(useCallback(signal => cashAdjustmentsApi.reconciliations((page - 1) * 20, signal), [page]), `${page}:${revision}`);
  if (!state.data) return state.error ? <Alert type="error" title={state.error.message} /> : <Spin />;
  return <><Table<Schema["CashReconciliationOut"]> rowKey="id" pagination={false} dataSource={state.data.items} scroll={{ x: 1100 }} columns={[
    { title: "核对日期", dataIndex: "as_of_date", width: 120 }, { title: "实际余额（元）", dataIndex: "actual_balance" },
    { title: "当时系统余额（元）", dataIndex: "system_balance" }, { title: "差额（元）", dataIndex: "difference" },
    { title: "核对状态", render: (_: unknown, row) => row.is_stale ? <Tag color="warning">资金已变化，需重核</Tag> : canReadField(row.field_access, "difference") ? <Tag color={row.difference === "0.00" ? "success" : "error"}>{row.difference === "0.00" ? "一致" : "有差异"}</Tag> : "无权限" },
    { title: "核对说明", dataIndex: "reason" }, { title: "依据", dataIndex: "evidence_reference" }, { title: "操作人", dataIndex: "actor_name", render: (value: string | null) => value ?? "—" }, { title: "记录时间", dataIndex: "created_at", render: formatDateTime, width: 170 },
  ]} /><Pagination current={page} total={state.data.total} pageSize={20} showSizeChanger={false} onChange={setPage} style={{ marginTop: 16 }} /></>;
}
