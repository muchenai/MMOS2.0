import { useCallback, useState } from "react";
import { Button, Space, Table, Tag, Typography } from "antd";
import { ValueTag } from "@mmos/ui";
import { startupApi } from "../projects/startupApi";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { handoffFailureMessage } from "../settlement/handoffMessage";

type Member = {
  billing_request_id: number;
  batch_id: number;
  project_code: string;
  project_name: string;
  acceptance_no: string;
  amount: string;
  current_target_amount: string;
  customer_name: string;
  customer_full_name?: string;
  taxpayer_id?: string;
  invoice_project_name?: string;
  tax_classification_code?: string;
  payment_terms_days?: number | null;
  pm_name: string;
  status: string;
};

type Row = {
  id: number;
  project_id: number;
  project_name: string;
  kind: string;
  title: string;
  status: string;
  created_at: string;
  completed_at: string | null;
  target_url: string;
  audience?: string;
  acceptance_task?: boolean;
  error_code?: string;
  customer_id?: number | null;
  total_amount?: string | null;
  member_count?: number;
  members?: Member[];
};

/** A missing value is shown as pending, never as an invented business value. */
function present(value?: string | null, placeholder = "待补充") {
  const text = (value ?? "").trim();
  return text || placeholder;
}

function pending(value?: string | null) {
  return !(value ?? "").trim();
}

export function ProjectWorkItems({ navigate, pendingStartup = false }: { navigate: (path: string) => void; pendingStartup?: boolean }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => startupApi.work((page - 1) * 20, signal, pendingStartup), [page, pendingStartup]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const invoiceRows = state.data.items.filter((row: Row) => row.acceptance_task);
  return <>
    {pendingStartup && <Typography.Title level={4}>启动资料待办</Typography.Title>}
    <Typography.Paragraph type="secondary">资料、状态维护及异常事项在对应业务处理成功后自动完成。</Typography.Paragraph>
    <Table rowKey="id" dataSource={state.data.items} scroll={{ x: 900 }}
      pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }}
      columns={[
        { title: "项目编号", dataIndex: "project_code" },
        { title: "项目", dataIndex: "project_name" },
        { title: "事项", dataIndex: "title" },
        { title: "状态", render: (_, row: Row) => <ValueTag label={row.status === "DONE" ? "已完成" : "待处理"} /> },
        { title: "原因", render: (_, row: Row) => row.error_code ? handoffFailureMessage(row.error_code, "财务交接未完成") : "—" },
        { title: "生成时间", dataIndex: "created_at", render: formatDateTime },
        { title: "完成时间", dataIndex: "completed_at", render: formatDateTime },
        { title: "操作", render: (_, row: Row) => <Button type="link" onClick={() => navigate(row.target_url)}>{row.status === "DONE" ? "查看记录" : pendingStartup ? "去填写" : "前往处理"}</Button> },
      ]} />
    {invoiceRows.length > 0 && <InvoiceTodoSection rows={invoiceRows} navigate={navigate} />}
  </>;
}

function isZeroAmount(value?: string | null) {
  return value != null && /^0+(?:\.0+)?$/.test(value.trim());
}

function isZeroTodo(row: Row) {
  return !!row.members?.length && row.members.every(member => isZeroAmount(member.current_target_amount));
}

function InvoiceTodoSection({ rows, navigate }: { rows: Row[]; navigate: (path: string) => void }) {
  return <>
    <Typography.Title level={5} style={{ marginTop: 24 }}>开票待办</Typography.Title>
    <Typography.Paragraph type="secondary">
      财务在同一行即可核对开票所需全部信息；长内容自动换行，待补充与待识别不是真实业务值。
    </Typography.Paragraph>
    {rows.map(row => <div key={row.id} style={{ border: "1px solid var(--mmos-border)", borderRadius: "var(--mmos-radius-control)", padding: 12, marginBottom: 12 }}>
      <Space wrap style={{ marginBottom: 8 }}>
        <Tag color={row.status === "DONE" ? "green" : "orange"}>{row.status === "DONE" ? isZeroTodo(row) ? "无需开票" : "已开票" : "待开票"}</Tag>
        <Typography.Text strong>{row.title}</Typography.Text>
        <Typography.Text type="secondary">合计 CNY {row.total_amount ?? "—"} · {row.member_count ?? 0} 条验收</Typography.Text>
        <Button type="link" onClick={() => navigate(row.target_url)}>{row.status === "DONE" ? isZeroTodo(row) ? "查看事项" : "查看发票" : "前往开票"}</Button>
      </Space>
      {(row.members ?? []).map(member => <div key={member.billing_request_id} style={{ overflowWrap: "anywhere", lineHeight: 1.9 }}>
        <Space wrap size={[16, 4]}>
          <span>项目：{member.project_name}</span>
          <span>客户：{member.customer_name}</span>
          <span>系统验收编号：{member.acceptance_no}</span>
          <span>开票状态：{member.status === "COMPLETED" ? isZeroAmount(member.current_target_amount) ? "无需开票" : "已开票" : "待开票"}</span>
          <span>购买方名称：{pending(member.customer_full_name) ? <Typography.Text type="secondary">待补充</Typography.Text> : member.customer_full_name}</span>
          <span>购买方税号：{pending(member.taxpayer_id) ? <Typography.Text type="secondary">待补充</Typography.Text> : member.taxpayer_id}</span>
          <span>开票项目名称：{pending(member.invoice_project_name) ? <Typography.Text type="secondary">待补充</Typography.Text> : member.invoice_project_name}</span>
          <span>税收编码：{pending(member.tax_classification_code) ? <Typography.Text type="secondary">待补充</Typography.Text> : member.tax_classification_code}</span>
          <span>验收金额：CNY {present(member.amount)}</span>
          <span>PM：{member.pm_name}</span>
        </Space>
      </div>)}
    </div>)}
  </>;
}
