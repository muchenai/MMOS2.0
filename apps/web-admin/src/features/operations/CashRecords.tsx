import { financeItems } from "../../shared/finance/financeItems";
import { canReadField } from "../../shared/finance/fieldAccess";
const Table = financeTable("cash");
import { financeTable } from "../../shared/finance/FinanceTable";
import { useCallback, useRef, useState } from "react";
import { Alert, Button, Collapse, Descriptions, Modal, Pagination, Space, Spin, Tag, Typography } from "antd";
import { clickableRow } from "@mmos/ui";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { cashApi, type CashEntry, type CashEntriesQuery } from "./cashApi";
import { CashJournalEditor } from "./CashJournalEditor";
import { CashEntryActions } from "./CashEntryActions";
import { cashPurposeLabel } from "./cashPurposes";
import { CashAllocationTable } from "./CashAllocationTable";
import { useCashResource } from "./useCashResource";
import { cashCents } from "./cashMoney";

const balanceLabels: Record<string, string> = { OPENING_UNCONFIRMED: "期初未确认", PENDING_REVIEW: "待核对", BEFORE_OPENING: "开账前记录", READY: "—" };
const inclusionLabels: Record<string, string> = { POSTED: "已记账", PENDING_REVIEW: "待核对", EXCLUDED: "不计入", REVERSED: "已冲销" };
const balanceFallback = (entry: CashEntry) => balanceLabels[entry.balance_status ?? ""] ?? "待核对";
const statusLabels: Record<string, string> = { linked: "已关联", partial: "部分关联", unlinked: "未关联", pending_check: "关联待核对", not_applicable: "—" };
export function CashRecords({ query, canManage, onChanged }: { query: CashEntriesQuery; canManage: boolean; onChanged?: () => void }) {
  const [page, setPage] = useState(1);
  const [detail, setDetail] = useState<number>();
  const [detailOpen, setDetailOpen] = useState(false);
  const trigger = useRef<HTMLElement | null>(null);
  const fallback = useRef<HTMLDivElement | null>(null);
  const openDetail = (id: number) => {
    trigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setDetail(id); setDetailOpen(true);
  };
  const restoreFocus = () => {
    setDetail(undefined);
    const target = trigger.current?.isConnected ? trigger.current : fallback.current;
    target?.focus();
  };
  const key = JSON.stringify(query);
  const [previousKey, setPreviousKey] = useState(key);
  if (previousKey !== key) { setPreviousKey(key); setPage(1); }
  const state = useCashResource(useCallback((signal) => cashApi.entries({ ...query, offset: (page - 1) * 20, limit: 20 }, signal), [query, page]), `${key}:${page}`);
  const changed = () => { state.reload(); onChanged?.(); window.dispatchEvent(new Event("cash-journal:changed")); };
  return <div ref={fallback} tabIndex={-1} aria-label="日记账列表">
    {state.error && <Alert type="error" showIcon title={state.error.message} description={state.data ? "保留上次成功读取的记录，可重试获取最新结果。" : undefined} action={<Button onClick={state.reload}>重试</Button>} />}
    {!state.data && !state.error ? <Spin aria-label="正在读取日记账" /> : state.data && <><Table<CashEntry> onRow={row => clickableRow(() => openDetail(row.id))} rowKey="id" size="small" pagination={false} dataSource={state.data.items} scroll={{ x: 1500 }} columns={[
      { title: "实际收付日期", dataIndex: "business_date", width: 116 }, { title: "摘要", dataIndex: "summary", ellipsis: true }, { title: "收付款人", dataIndex: "payer", render: (value: string) => value || "未填写" },
      { title: "银行账户", dataIndex: "account_label", render: (value: string | null) => value ?? "未归属" },
      { title: "账户余额（元）", dataIndex: "account_balance", render: (value: string | null) => value ?? "待核对" },
      { title: "内部转账", dataIndex: "transfer_status", render: (value: string | null) => value === "PAIRED" || value === "ACTIVE" ? "已配对" : value === "IN_TRANSIT" ? "在途" : "—" },
      { title: "资金用途", dataIndex: "purpose", render: cashPurposeLabel },
      { title: "收入（元）", dataIndex: "income", align: "right" }, { title: "支出（元）", dataIndex: "expense", align: "right" },
      { title: "变动前余额（元）", dataIndex: "balance_before", render: (value: string | null, entry: CashEntry) => value ?? balanceFallback(entry) },
      { title: "变动后余额（元）", dataIndex: "balance", render: (value: string | null, entry: CashEntry) => value ?? balanceFallback(entry) },
      { title: "记账状态", dataIndex: "inclusion_state", render: (value: string | null) => inclusionLabels[value ?? ""] ?? "待核对" },
      { title: "操作人", dataIndex: "recorded_actor_name", render: (value: string | null) => value || "未知" },
      { title: "已关联（元）", dataIndex: "allocated_amount", align: "right", render: (value: string | undefined) => value ?? "待核对" },
      { title: "未关联（元）", dataIndex: "unallocated_amount", align: "right", render: (value: string | undefined) => value ?? "待核对" },
      ...(query.category ? [{ title: "所选分类分配金额", dataIndex: "selected_category_amount", align: "right" as const }] : []),
      { title: "关联情况", dataIndex: "allocation_status", render: (value: string) => <Tag color={value === "pending_check" ? "orange" : undefined}>{statusLabels[value] ?? value}</Tag> },
      { title: "状态", render: (_: unknown, entry: CashEntry) => entry.status === "VOIDED" ? "已作废" : entry.is_opening ? "期初" : "有效" },
      { title: "登记时间", dataIndex: "created_at", render: formatDateTime, width: 170 },
      { title: "操作", render: (_: unknown, entry: CashEntry) => <Button type="link" onClick={() => openDetail(entry.id)}>查看明细</Button> },
    ]} locale={{ emptyText: "当前条件没有登记记录；不代表已核实零业务。" }} /><Pagination current={page} total={state.data.total} pageSize={20} showSizeChanger={false} onChange={setPage} style={{ marginTop: 16 }} /></>}
    {detail !== undefined && <CashDetail entryId={detail} canManage={canManage} open={detailOpen} onClose={() => setDetailOpen(false)} afterClose={restoreFocus} onChanged={changed} />}
  </div>;
}

export function CashDetail({ entryId, canManage, onClose, onChanged, open = true, afterClose }: { open?: boolean; afterClose?: () => void; entryId: number; canManage: boolean; onClose: () => void; onChanged: () => void }) {
  const state = useCashResource(useCallback((signal) => cashApi.detail(entryId, signal), [entryId]), String(entryId));
  const [append, setAppend] = useState(false);
  const entry = state.data;
  const changed = () => { state.reload(); onChanged(); };
  return <Modal
    title={`日记账 #${entryId}`}
    open={open}
    afterClose={afterClose}
    centered
    width={1000}
    onCancel={onClose}
    footer={<Button onClick={onClose}>返回列表</Button>}
    styles={{ body: { maxHeight: "65vh", overflowY: "auto", paddingRight: 8 } }}
  >
    {state.error && <Alert type="error" title={state.error.message} />}
    {!entry && !state.error && <Spin />}
    {entry && <>
      <Space style={{ marginBottom: 16 }}>{canManage && ["MANUAL", "INVOICE_LEDGER", "BANK_IMPORT"].includes(entry.source_kind ?? "") && entry.status === "ACTIVE" && !entry.is_opening && (cashCents(entry.unallocated_amount) ?? 0n) > 0n && <Button type="primary" onClick={() => setAppend(true)}>追加业务关联</Button>}<Tag>版本 {entry.version}</Tag><Tag>{canReadField(entry.field_access, "status") ? entry.status === "VOIDED" ? "已作废" : "有效" : "无权限"}</Tag></Space>
      <CashEntryActions entry={entry} onChanged={changed} onDenied={state.deny} />
      {canReadField(entry.field_access, 'source_kind') && entry.bank_import_batch_id != null && <Space style={{ marginBottom: 16 }}><a href={`/finance/banking?batch=${entry.bank_import_batch_id}`}>导入批次 #{entry.bank_import_batch_id}</a>{entry.bank_import_row_id != null && <Typography.Text>原始行 #{entry.bank_import_row_id}</Typography.Text>}</Space>}
      {entry.source_kind === "LEGACY" && (!entry.inclusion_state || entry.inclusion_state === "PENDING_REVIEW") && <Alert type="info" title="历史来源待核对" style={{ marginBottom: 16 }} />}
      <Descriptions column={1} bordered size="small" items={financeItems(entry.field_access, { account: "account_label", accountBalance: "account_balance", transfer: "transfer_status", date: "business_date", purpose: "purpose", evidence: "evidence_reference", reference: "transaction_reference", referenceScope: "reference_scope", original: "original_entry_id", summary: "summary", payer: "payer", income: "income", expense: "expense", opening: "is_opening", remarks: "remarks", balance: "balance", before: "balance_before", actor: "recorded_actor", inclusion: "inclusion_state", allocated: "allocated_amount", unallocated: "unallocated_amount" }, [
        { key: "account", label: "银行账户", children: entry.account_label ?? "未归属" }, { key: "accountBalance", label: "账户余额", children: entry.account_balance ?? "待核对" }, { key: "transfer", label: "转账状态", children: entry.transfer_status ?? "—" },
        { key: "date", label: "实际收付日期", children: entry.business_date }, { key: "created", label: "登记时间", children: formatDateTime(entry.created_at) }, { key: "updated", label: "最近操作时间", children: formatDateTime(entry.updated_at) }, { key: "summary", label: "摘要", children: entry.summary }, { key: "payer", label: "收付款人", children: entry.payer || "未填写" },
        { key: "purpose", label: "资金用途", children: cashPurposeLabel(entry.purpose) }, { key: "evidence", label: "收付依据", children: entry.evidence_reference || "—" }, { key: "reference", label: "交易凭证号", children: entry.transaction_reference || "—" }, { key: "referenceScope", label: "凭证来源", children: entry.reference_scope || "—" }, { key: "original", label: "原流水", children: entry.original_entry_id ? `#${entry.original_entry_id}` : "—" }, { key: "income", label: "收入（元）", children: entry.income }, { key: "expense", label: "支出（元）", children: entry.expense }, { key: "opening", label: "期初记录", children: entry.is_opening ? "是，排除实际收支" : "否" }, { key: "remarks", label: "备注", children: entry.remarks || "—" },
        { key: "before", label: "变动前余额（元）", children: entry.balance_before ?? balanceFallback(entry) }, { key: "balance", label: "变动后余额（元）", children: entry.balance ?? balanceFallback(entry) }, { key: "actor", label: "操作人", children: entry.recorded_actor_name || "未知" }, { key: "inclusion", label: "记账状态", children: inclusionLabels[entry.inclusion_state ?? ""] ?? "待核对" }, { key: "allocated", label: "已关联（元）", children: entry.allocated_amount ?? "待核对" }, { key: "unallocated", label: "未关联（元）", children: entry.unallocated_amount ?? "待核对" },
      ])} />
      <Typography.Title level={5}>业务分配 · {statusLabels[entry.allocation_status ?? ""]}</Typography.Title>
      <CashAllocationTable rows={entry.allocations} />
      <Typography.Title level={5}>操作历史</Typography.Title>
      <Collapse items={(entry.history ?? []).map((revision) => ({ key: revision.version, label: `版本 ${revision.version} · ${{ created: "登记", updated: "历史更正", voided: "历史作废", allocated: "追加关联", appended: "追加关联", returned: "登记实际退回或归还", corrected: "更正流水", history_review: "核对历史流水" }[revision.action] ?? revision.action} · ${canReadField(revision.field_access, "history_actor") ? `操作者 #${revision.actor_id}` : "操作人无权限"} · ${formatDateTime(revision.created_at)}`, children: <><Typography.Paragraph>{revision.reason || "—"}</Typography.Paragraph><Descriptions column={1} items={financeItems(revision.snapshot.field_access, { summary: "summary", date: "business_date", payer: "payer", income: "income", expense: "expense", remarks: "remarks" }, [{ key: "summary", label: "摘要", children: revision.snapshot.summary }, { key: "date", label: "实际收付日期", children: revision.snapshot.business_date }, { key: "payer", label: "收付款人", children: revision.snapshot.payer || "未填写" }, { key: "income", label: "收入", children: revision.snapshot.income }, { key: "expense", label: "支出", children: revision.snapshot.expense }, { key: "remarks", label: "备注", children: revision.snapshot.remarks || "—" }])} /><CashAllocationTable rows={revision.snapshot.allocations} label={`版本 ${revision.version} 的业务分配`} /></> }))} />
      {append && <CashJournalEditor key={`${entry.id}:${entry.version}`} open entry={entry} canManage={canManage} onClose={() => setAppend(false)} onSaved={changed} onDenied={state.deny} />}
    </>}
  </Modal>;
}
