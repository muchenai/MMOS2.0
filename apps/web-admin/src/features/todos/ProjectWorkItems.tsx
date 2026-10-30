import { useCallback, useState } from "react";
import { Button, Space, Table, Tag, Typography } from "antd";
import { ValueTag } from "@mmos/ui";
import { CheckOutlined, CopyOutlined } from "@ant-design/icons";
import type { Schema } from "../projects/api";
import { startupApi } from "../projects/startupApi";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { handoffFailureMessage } from "../settlement/handoffMessage";
import { useTodoPageRange, useTodoPagination } from "./useTodoView";

type Row = Schema["ProjectWorkItemOut"];

function InvoiceFact({ label, value, missing = "待补充", suffix = "" }: { label: string; value?: string | null; missing?: string; suffix?: string }) {
  const actual = value?.trim();
  const absent = !actual || actual === "待补充" || actual === "待识别";
  return <span>{label}：{absent ? <Typography.Text type="secondary">{missing}</Typography.Text> : <Typography.Text copyable={{ text: actual, tooltips: ["复制", "已复制"], icon: [<CopyOutlined key="copy" aria-label={`复制${label}`} />, <CheckOutlined key="copied" aria-label={`已复制${label}`} />] }}>{actual}{suffix}</Typography.Text>}</span>;
}
export function ProjectWorkItems({ navigate, pendingStartup = false, compact = false }: { navigate: (path: string) => void; pendingStartup?: boolean; compact?: boolean }) {
  const [page, setPage] = useState(1);
  const paging = useTodoPagination(`work.${pendingStartup ? 'startup' : 'all'}`, compact);
  const offset = compact ? paging.offset : (page - 1) * 20;
  const limit = compact ? paging.pageSize : 20;
  const state = useResource(useCallback((signal: AbortSignal) => startupApi.work(offset, signal, pendingStartup, limit), [offset, pendingStartup, limit]), { refreshOnPermissionsChanged: true });
  useTodoPageRange(state.data?.count, paging, compact);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const invoiceRows = state.data.items.filter((row: Row) => row.acceptance_task);
  return <>
    {!compact && pendingStartup && <Typography.Title level={4}>启动资料待办</Typography.Title>}
    {compact ? <div className="todo-list-toolbar"><span>业务处理成功后自动完成<span className="todo-total">共 {state.data.count} 项</span></span><Button type="text" onClick={state.reload}>刷新</Button></div> : <Typography.Paragraph type="secondary">资料、状态维护及异常事项在对应业务处理成功后自动完成。</Typography.Paragraph>}
    <Table className={compact ? 'todo-table' : undefined} rowKey="id" dataSource={state.data.items} scroll={{ x: 900 }}
      pagination={compact ? { ...paging.pagination, total: state.data.count } : { current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }}
      expandable={compact && invoiceRows.length > 0 ? { rowExpandable: row => !!row.acceptance_task, expandedRowRender: row => <InvoiceTodoSection rows={[row]} navigate={navigate} compact />, columnTitle: '明细', columnWidth: 60 } : undefined}
      columns={[
        ...(!compact ? [{ title: "项目编号", dataIndex: "project_code" }] : []),
        { title: "项目", dataIndex: "project_name", render: (value: string, row: Row) => compact ? <div><span className="todo-subject-title" title={value}>{value}</span><span className="todo-muted">{row.project_code}</span></div> : value },
        { title: "事项", dataIndex: "title" },
        { title: "状态", render: (_, row: Row) => <ValueTag label={row.status === "DONE" ? "已完成" : "待处理"} /> },
        { title: compact ? "摘要" : "原因", render: (_, row: Row) => row.error_code ? handoffFailureMessage(row.error_code, "财务交接未完成") : compact && row.acceptance_task ? <span>当前开票 CNY {row.current_target_total_amount ?? '—'}<br /><span className="todo-muted">{row.member_count ?? 0} 条验收 · 展开明细核对</span></span> : "—" },
        { title: "生成时间", dataIndex: "created_at", render: formatDateTime },
        { title: "完成时间", dataIndex: "completed_at", render: formatDateTime },
        { title: "操作", render: (_, row: Row) => <Button type="link" onClick={() => navigate(row.target_url)}>{row.status === "DONE" ? "查看记录" : pendingStartup ? "去填写" : "前往处理"}</Button> },
      ]} />
    {!compact && invoiceRows.length > 0 && <InvoiceTodoSection rows={invoiceRows} navigate={navigate} />}
  </>;
}

function isZeroAmount(value?: string | null) {
  return value != null && /^0+(?:\.0+)?$/.test(value.trim());
}

function isZeroTodo(row: Row) {
  return !!row.members?.length && row.members.every(member => isZeroAmount(member.current_target_amount));
}

function InvoiceTodoSection({ rows, navigate, compact = false }: { rows: Row[]; navigate: (path: string) => void; compact?: boolean }) {
  return <div className={compact ? 'todo-invoice-details' : undefined}>
    {!compact && <><Typography.Title level={5} style={{ marginTop: 24 }}>开票待办</Typography.Title>
    <Typography.Paragraph type="secondary">
      财务在同一行即可核对开票所需全部信息；长内容自动换行，仅真实值可复制。已开票时，流水号、数量及单价为整票信息，金额为本验收分项。
    </Typography.Paragraph></>}
    {rows.map(row => <div key={row.id} style={compact ? undefined : { border: "1px solid var(--mmos-border)", borderRadius: "var(--mmos-radius-control)", padding: 12, marginBottom: 12 }}>
      <Space wrap style={{ marginBottom: 8 }}>
        <Tag color={row.status === "DONE" ? "green" : "orange"}>{row.status === "DONE" ? isZeroTodo(row) ? "无需开票" : "已开票" : "待开票"}</Tag>
        <Typography.Text strong>{row.title}</Typography.Text>
        <Typography.Text type="secondary">原交接合计 CNY {row.total_amount ?? "—"} · 当前开票合计 CNY {row.current_target_total_amount ?? "—"} · {row.member_count ?? 0} 条验收</Typography.Text>
        <Button type="link" onClick={() => navigate(row.target_url)}>{row.status === "DONE" ? isZeroTodo(row) ? "查看事项" : "查看发票" : "前往开票"}</Button>
      </Space>
      {(row.members ?? []).map(member => <div key={member.billing_request_id} style={{ overflowWrap: "anywhere", lineHeight: 1.9 }}>
        <Space className={compact ? 'todo-invoice-facts' : undefined} wrap size={[16, 4]}>
          <span>项目：{member.project_name}</span>
          <span>客户：{member.customer_name}</span>
          <span>系统验收编号：{member.acceptance_no}</span>
          <span>开票状态：{member.status === "COMPLETED" ? isZeroAmount(member.current_target_amount) ? "无需开票" : "已开票" : "待开票"}</span>
          <InvoiceFact label="发票流水号" value={member.invoice_serial_number} />
          <InvoiceFact label="发票类型" value={member.invoice_type} />
          <InvoiceFact label="是否含税" value={member.is_tax_inclusive == null ? null : member.is_tax_inclusive ? "含税" : "不含税"} />
          <InvoiceFact label="购买方名称" value={member.customer_full_name} />
          <InvoiceFact label="购买方税号" value={member.taxpayer_id} />
          <InvoiceFact label="OCR备注" value={member.ocr_remark} missing="待识别" />
          <InvoiceFact label="开票项目名称" value={member.invoice_project_name} />
          <InvoiceFact label="税收编码" value={member.tax_classification_code} />
          <InvoiceFact label="数量" value={member.quantity} />
          <InvoiceFact label="单价" value={member.unit_price} />
          <InvoiceFact label="金额" value={member.current_target_amount} suffix=" CNY" />
          <InvoiceFact label="税率" value={member.tax_rate} suffix="%" />          <span>PM：{member.pm_name}</span>
        </Space>
      </div>)}
    </div>)}
  </div>;
}
