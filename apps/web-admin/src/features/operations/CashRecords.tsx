import { financeItems } from "../../shared/finance/financeItems";
import { canReadField } from "../../shared/finance/fieldAccess";
const Table = financeTable("cash");
import { financeTable } from "../../shared/finance/FinanceTable";
import { useCallback, useState } from "react";
import { Alert, Button, Collapse, Descriptions, Modal, Pagination, Space, Spin, Tag, Typography } from "antd";
import { clickableRow } from "@mmos/ui";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { cashApi, type CashEntry, type CashEntriesQuery } from "./cashApi";
import { CashJournalEditor } from "./CashJournalEditor";
import { CashAllocationTable } from "./CashAllocationTable";
import { useCashResource } from "./useCashResource";
import { cashCents } from "./cashMoney";

const statusLabels: Record<string, string> = { linked: "已关联", partial: "部分关联", unlinked: "未关联", pending_check: "关联待核对", not_applicable: "—" };
export function CashRecords({ query, canManage, onChanged }: { query: CashEntriesQuery; canManage: boolean; onChanged?: () => void }) {
  const [page, setPage] = useState(1);
  const [detail, setDetail] = useState<number>();
  const key = JSON.stringify(query);
  const [previousKey, setPreviousKey] = useState(key);
  if (previousKey !== key) { setPreviousKey(key); setPage(1); }
  const state = useCashResource(useCallback((signal) => cashApi.entries({ ...query, offset: (page - 1) * 20, limit: 20 }, signal), [query, page]), `${key}:${page}`);
  const changed = () => { state.reload(); onChanged?.(); window.dispatchEvent(new Event("cash-journal:changed")); };
  return <>
    {state.error && <Alert type="error" showIcon title={state.error.message} description={state.data ? "保留上次成功读取的记录，可重试获取最新结果。" : undefined} action={<Button onClick={state.reload}>重试</Button>} />}
    {!state.data && !state.error ? <Spin aria-label="正在读取日记账" /> : state.data && <><Table<CashEntry> onRow={row => clickableRow(() => setDetail(row.id))} rowKey="id" size="small" pagination={false} dataSource={state.data.items} scroll={{ x: 1500 }} columns={[
      { title: "实际收付日期", dataIndex: "business_date", width: 116 }, { title: "摘要", dataIndex: "summary", ellipsis: true }, { title: "收付款人", dataIndex: "payer", render: (value: string) => value || "未填写" },
      { title: "收入（元）", dataIndex: "income", align: "right" }, { title: "支出（元）", dataIndex: "expense", align: "right" },
      { title: "余额（元）", dataIndex: "balance", render: (value: string | null) => value ?? "期初待确认" },
      { title: "已关联（元）", dataIndex: "allocated_amount", align: "right", render: (value: string | undefined) => value ?? "待核对" },
      { title: "未关联（元）", dataIndex: "unallocated_amount", align: "right", render: (value: string | undefined) => value ?? "待核对" },
      ...(query.category ? [{ title: "所选分类分配金额", dataIndex: "selected_category_amount", align: "right" as const }] : []),
      { title: "关联情况", dataIndex: "allocation_status", render: (value: string) => <Tag color={value === "pending_check" ? "orange" : undefined}>{statusLabels[value] ?? value}</Tag> },
      { title: "状态", render: (_: unknown, entry: CashEntry) => entry.status === "VOIDED" ? "已作废" : entry.is_opening ? "期初" : "有效" },
      { title: "登记时间", dataIndex: "created_at", render: formatDateTime, width: 170 },
      { title: "操作", render: (_: unknown, entry: CashEntry) => <Button type="link" onClick={() => setDetail(entry.id)}>查看明细</Button> },
    ]} locale={{ emptyText: "当前条件没有登记记录；不代表已核实零业务。" }} /><Pagination current={page} total={state.data.total} pageSize={20} showSizeChanger={false} onChange={setPage} style={{ marginTop: 16 }} /></>}
    {detail !== undefined && <CashDetail entryId={detail} canManage={canManage} onClose={() => setDetail(undefined)} onChanged={changed} />}
  </>;
}

export function CashDetail({ entryId, canManage, onClose, onChanged }: { entryId: number; canManage: boolean; onClose: () => void; onChanged: () => void }) {
  const state = useCashResource(useCallback((signal) => cashApi.detail(entryId, signal), [entryId]), String(entryId));
  const [append, setAppend] = useState(false);
  const entry = state.data;
  const changed = () => { state.reload(); onChanged(); };
  return <Modal
    title={`日记账 #${entryId}`}
    open
    centered
    width={1000}
    onCancel={onClose}
    footer={<Button onClick={onClose}>返回列表</Button>}
    styles={{ body: { maxHeight: "65vh", overflowY: "auto", paddingRight: 8 } }}
  >
    {state.error && <Alert type="error" title={state.error.message} />}
    {!entry && !state.error && <Spin />}
    {entry && <>
      <Space style={{ marginBottom: 16 }}>{canManage && ["MANUAL", "INVOICE_LEDGER"].includes(entry.source_kind ?? "") && entry.status === "ACTIVE" && !entry.is_opening && (cashCents(entry.unallocated_amount) ?? 0n) > 0n && <Button type="primary" onClick={() => setAppend(true)}>追加业务关联</Button>}<Tag>版本 {entry.version}</Tag><Tag>{canReadField(entry.field_access, "status") ? entry.status === "VOIDED" ? "已作废" : "有效" : "无权限"}</Tag></Space>
      {entry.source_kind === "LEGACY" && <Alert type="info" title="历史来源尚待核对，本轮仅查看" style={{ marginBottom: 16 }} />}
      <Descriptions column={1} bordered size="small" items={financeItems(entry.field_access, { date: "business_date", summary: "summary", payer: "payer", income: "income", expense: "expense", opening: "is_opening", remarks: "remarks", balance: "balance", allocated: "allocated_amount", unallocated: "unallocated_amount" }, [
        { key: "date", label: "实际收付日期", children: entry.business_date }, { key: "created", label: "登记时间", children: formatDateTime(entry.created_at) }, { key: "updated", label: "最近操作时间", children: formatDateTime(entry.updated_at) }, { key: "summary", label: "摘要", children: entry.summary }, { key: "payer", label: "收付款人", children: entry.payer || "未填写" },
        { key: "income", label: "收入（元）", children: entry.income }, { key: "expense", label: "支出（元）", children: entry.expense }, { key: "opening", label: "期初记录", children: entry.is_opening ? "是，排除实际收支" : "否" }, { key: "remarks", label: "备注", children: entry.remarks || "—" },
        { key: "balance", label: "余额（元）", children: entry.balance ?? "期初待确认" }, { key: "allocated", label: "已关联（元）", children: entry.allocated_amount ?? "待核对" }, { key: "unallocated", label: "未关联（元）", children: entry.unallocated_amount ?? "待核对" },
      ])} />
      <Typography.Title level={5}>业务分配 · {statusLabels[entry.allocation_status ?? ""]}</Typography.Title>
      <CashAllocationTable rows={entry.allocations} />
      <Typography.Title level={5}>操作历史</Typography.Title>
      <Collapse items={(entry.history ?? []).map((revision) => ({ key: revision.version, label: `版本 ${revision.version} · ${{ created: "登记", updated: "历史更正", voided: "历史作废", allocated: "追加关联", appended: "追加关联" }[revision.action] ?? revision.action} · ${canReadField(revision.field_access, "history_actor") ? `操作者 #${revision.actor_id}` : "操作人无权限"} · ${formatDateTime(revision.created_at)}`, children: <><Typography.Paragraph>{revision.reason || "—"}</Typography.Paragraph><Descriptions column={1} items={financeItems(revision.snapshot.field_access, { summary: "summary", date: "business_date", payer: "payer", income: "income", expense: "expense", remarks: "remarks" }, [{ key: "summary", label: "摘要", children: revision.snapshot.summary }, { key: "date", label: "实际收付日期", children: revision.snapshot.business_date }, { key: "payer", label: "收付款人", children: revision.snapshot.payer || "未填写" }, { key: "income", label: "收入", children: revision.snapshot.income }, { key: "expense", label: "支出", children: revision.snapshot.expense }, { key: "remarks", label: "备注", children: revision.snapshot.remarks || "—" }])} /><CashAllocationTable rows={revision.snapshot.allocations} label={`版本 ${revision.version} 的业务分配`} /></> }))} />
      {append && <CashJournalEditor key={`${entry.id}:${entry.version}`} open entry={entry} canManage={canManage} onClose={() => setAppend(false)} onSaved={changed} onDenied={state.deny} />}
    </>}
  </Modal>;
}
