import { reasonTextAreaProps } from "@mmos/ui";
import { FilePreviewLink } from "../../shared/files/FilePreviewLink";
import { useCallback, useRef, useState } from "react";
import { Alert, Button, Input, Modal, Pagination, Select, Space, Table } from "antd";
import { useMutation, useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { AcceptanceV2Actions } from "./AcceptanceV2";
import { groupApi } from "./groupApi";
import { companyLabel } from "../projects/customerContactDefinitions";
import type { Acceptance } from "./api";
import { refreshTodos } from "../todos/api";

function sumAmounts(rows: Acceptance[]) {
  const cents = rows.reduce((sum, row) => { const [whole, fraction = ""] = row.amount.split("."); return sum + BigInt(whole) * 100n + BigInt(fraction.padEnd(2, "0")); }, 0n);
  return `${cents / 100n}.${String(cents % 100n).padStart(2, "0")}`;
}

function GroupSelection({ onApproved, onDenied }: { onApproved: (id: number) => void; onDenied: (error: Error) => void }) {
  const [search, setSearch] = useState("");
  const [customerId, setCustomerId] = useState<number>();
  const [companyId, setCompanyId] = useState<number>();
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Acceptance[]>([]);
  const [reason, setReason] = useState("");
  const intent = useRef<{ content: string; key: string } | null>(null);
  const state = useResource(useCallback((signal: AbortSignal) => groupApi.candidates({ search, customer_id: customerId, company_id: companyId, offset: (page - 1) * 50, limit: 50 }, signal), [search, customerId, companyId, page]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(error => { setSelected([]); state.deny(error); onDenied(error); });
  const changed = () => { setSelected([]); state.reload(); };
  const selectedCustomer = selected[0]?.source?.customer_id;
  const selectedCompany = selected[0]?.company_id;
  const validSelection = selected.length > 0 && selected.every(row => row.company_id != null) && new Set(selected.map(row => row.company_id)).size === 1 && new Set(selected.map(row => row.source?.customer_id)).size === 1;
  const approve = () => {
    if (!state.data || !validSelection) return;
    const body = { items: selected.map(row => ({ acceptance_id: row.acceptance_id, version: row.version })).sort((a, b) => a.acceptance_id - b.acceptance_id), reason: reason.trim() };
    const content = JSON.stringify(body);
    if (intent.current?.content !== content) intent.current = { content, key: createIdempotencyKey() };
    void mutation.run(() => groupApi.approve({ ...body, idempotency_key: intent.current!.key }), group => { refreshTodos(); onApproved(group.id); });
  };
  const customers = new Map((state.data?.items ?? []).map(row => [Number(row.source?.customer_id), String(row.source?.customer_name)]));
  const companies = new Map((state.data?.items ?? []).filter(row => row.company_id != null).map(row => [row.company_id!, companyLabel(row.company_snapshot)]));
  return <Space orientation="vertical" style={{ width: "100%" }}>
    <Alert type="info" showIcon title="选择同一公司主体的一条或多条验收。需整改的记录请先单独退回。通过后不可撤销或重新组合；最终分项仅结束其所属项目。" />
    <Space wrap><Input.Search placeholder="搜索客户、项目、验收编号" onSearch={value => { setSearch(value.trim()); setPage(1); setSelected([]); }} /><Select aria-label="合并验收客户" allowClear placeholder="全部客户" style={{ minWidth: 200 }} value={customerId} options={[...customers].map(([value, label]) => ({ value, label }))} onChange={value => { setCustomerId(value); setCompanyId(undefined); setPage(1); setSelected([]); }} /><Select aria-label="合并验收公司主体" allowClear placeholder="全部公司主体" style={{ minWidth: 260 }} value={companyId} options={[...companies].map(([value, label]) => ({ value, label }))} onChange={value => { setCompanyId(value); setPage(1); setSelected([]); }} /></Space>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><Table<Acceptance> rowKey="acceptance_id" dataSource={state.data.items} pagination={false} scroll={{ x: 1100 }} rowSelection={{ selectedRowKeys: selected.map(row => row.acceptance_id), onChange: (_, rows) => setSelected(rows), getCheckboxProps: row => ({ disabled: mutation.pending || !row.can_approve || row.company_id == null || (selectedCompany != null && row.company_id !== selectedCompany) || (selectedCustomer !== undefined && row.source?.customer_id !== selectedCustomer) }) }} columns={[
      { title: "客户", render: (_, row) => String(row.source?.customer_name) }, { title: "公司主体", render: (_, row) => companyLabel(row.company_snapshot) }, { title: "项目", dataIndex: "project_name" }, { title: "验收编号", dataIndex: "acceptance_no" },
      { title: "类型", render: (_, row) => row.is_final ? "最终" : "阶段" }, { title: "周期", render: (_, row) => `${row.period_start} 至 ${row.period_end}` }, { title: "金额（CNY）", dataIndex: "amount" },
      { title: "依据", render: (_, row) => row.evidence_file_id ? <FilePreviewLink fileId={row.evidence_file_id} label="查看截图" /> : "—" },
      { title: "单独处理", render: (_, row) => <AcceptanceV2Actions batch={{ ...row, can_approve: false, can_review: row.can_return }} onChanged={changed} onDenied={state.deny} /> },
    ]} /><Pagination current={page} pageSize={50} total={state.data.count} showSizeChanger={false} onChange={value => { setPage(value); setSelected([]); }} />
    <strong>已选 {selected.length} 条，合计 {sumAmounts(selected)} CNY</strong>
    <Input.TextArea aria-label="合并审核意见" placeholder="审核意见（可选）" {...reasonTextAreaProps} value={reason} onChange={event => setReason(event.target.value)} />
    {mutation.error && <Alert type="error" title={mutation.error.message} action={<Button onClick={changed}>刷新候选</Button>} />}
    <Button type="primary" loading={mutation.pending} disabled={!validSelection || mutation.pending} onClick={approve}>合并通过所选验收</Button></>}
  </Space>;
}

export function AcceptanceGroups({ onApproved, onDenied }: { onApproved: (id: number) => void; onDenied: (error: Error) => void }) {
  const [open, setOpen] = useState(false);
  return <><Button onClick={() => setOpen(true)}>合并审核</Button><Modal title="同主体合并验收" open={open} onCancel={() => setOpen(false)} footer={null} width="min(1280px, calc(100vw - 32px))" destroyOnHidden>{open && <GroupSelection onDenied={onDenied} onApproved={id => { setOpen(false); onApproved(id); }} />}</Modal></>;
}
