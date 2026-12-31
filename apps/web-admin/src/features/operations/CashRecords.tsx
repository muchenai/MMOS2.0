import { financeItems } from "../../shared/finance/financeItems";
import { canEditField, canReadField } from "../../shared/finance/fieldAccess";
const Table = financeTable("cash");
import { financeTable } from "../../shared/finance/FinanceTable";
import { useCallback, useRef, useState, type RefObject } from "react";
import { ledgerSlot } from "../../shared/finance/ledgerSlot";
import { ScrollListNotices } from "../../shared/finance/scrollListSlots";
import { Alert, Button, Descriptions, Grid, Modal, Pagination, Space, Spin, Tag, Typography, type TableColumnsType } from "antd";
import { clickableRow } from "@mmos/ui";
import { useClampPage } from "../../shared/navigation/usePersistedState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { cashApi, type CashEntry, type CashEntriesQuery } from "./cashApi";
import { CashJournalEditor } from "./CashJournalEditor";
import { CashTransferAction } from "./CashTransferAction";
import { CashEntryActions } from "./CashEntryActions";
import { cashPurposeLabel } from "./cashPurposes";
import { CashAllocationTable } from "./CashAllocationTable";
import { useCashResource } from "./useCashResource";
import { cashCents } from "./cashMoney";
import { formatCashDisplay } from "./cashDisplay";
// BankImports imports CashDetail as well; both sides use the other only while rendering, so the cycle is safe.
import { BankImportDetail } from "../banking/BankImports";

const balanceLabels: Record<string, string> = { OPENING_UNCONFIRMED: "期初未确认", PENDING_REVIEW: "待核对", BEFORE_OPENING: "开账前记录", READY: "—" };
const inclusionLabels: Record<string, string> = { POSTED: "已记账", PENDING_REVIEW: "待核对", EXCLUDED: "不计入", REVERSED: "已冲销" };
const balanceFallback = (entry: CashEntry) => balanceLabels[entry.balance_status ?? ""] ?? "待核对";
const statusLabels: Record<string, string> = { linked: "已关联", partial: "部分关联", unlinked: "未关联", pending_check: "关联待核对", not_applicable: "—" };
const sharedStatusColors: Record<string, string | undefined> = { pending_check: "orange" };
const journalStatusColors: Record<string, string | undefined> = { ...sharedStatusColors, linked: "green", partial: "warning", unlinked: "red" };
function renderJournalAmount(_: unknown, entry: CashEntry) {
  const canReadIncome = canReadField(entry.field_access, "income");
  const canReadExpense = canReadField(entry.field_access, "expense");
  const income = canReadIncome ? cashCents(entry.income) : null;
  const expense = canReadExpense ? cashCents(entry.expense) : null;
  if (income !== null && income > 0n) {
    return <span className="cash-journal-amount cash-journal-amount--income">+{formatCashDisplay(entry.income)}</span>;
  }
  if (expense !== null && expense > 0n) {
    return <span className="cash-journal-amount cash-journal-amount--expense">-{formatCashDisplay(entry.expense)}</span>;
  }
  if (!canReadIncome || !canReadExpense) return "无权限";
  return income === 0n && expense === 0n ? "0.00" : "—";
}

export function CashRecords({ query, page: controlledPage, onPageChange, canManage, readOnly = false, journalView = false, onChanged, approvalContext, sticky, pager }: {
  query: CashEntriesQuery; page?: number; onPageChange?: (page: number) => void; canManage: boolean; onChanged?: () => void; approvalContext?: { id: number; label: string }; sticky?: boolean;
  /** Browsing context (bank account pages): entry actions are handled in the journal, not here. */
  readOnly?: boolean;
  journalView?: boolean;
  /** Footer slot of a viewport-locked frame; the frame then owns the scrolling and the pager. */
  pager?: RefObject<HTMLDivElement | null>;
}) {
  const screens = Grid.useBreakpoint();
  const [localPage, setLocalPage] = useState(1);
  const controlled = controlledPage !== undefined && onPageChange !== undefined;
  const page = controlled ? controlledPage : localPage;
  const setPage = useCallback((nextPage: number) => {
    if (controlled) onPageChange(nextPage);
    else setLocalPage(nextPage);
  }, [controlled, onPageChange]);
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
    const target = trigger.current?.isConnected ? trigger.current : fallback.current ?? document.getElementById("page-title");
    target?.focus();
  };
  const key = JSON.stringify(query);
  const [previousKey, setPreviousKey] = useState(key);
  if (previousKey !== key) {
    setPreviousKey(key);
    if (!controlled) setLocalPage(1);
  }
  const state = useCashResource(useCallback((signal) => cashApi.entries({ ...query, offset: (page - 1) * 20, limit: 20 }, signal), [query, page]), `${key}:${page}`);
  useClampPage(state.data?.total, page, 20, setPage, state.data !== undefined);
  const changed = () => { state.reload(); onChanged?.(); window.dispatchEvent(new Event("cash-journal:changed")); };
  const failure = state.error && <Alert type="error" showIcon title={state.error.message} description={state.data ? "保留上次成功读取的记录，可重试获取最新结果。" : undefined} action={<Button onClick={state.reload}>重试</Button>} />;
  const statusColors = journalView ? journalStatusColors : sharedStatusColors;
  const amountColumns: TableColumnsType<CashEntry> = journalView
    ? [{ key: "journalAmount", title: "收支（元）", align: "right", render: renderJournalAmount }]
    : [{ title: "收入（元）", dataIndex: "income", align: "right", render: formatCashDisplay }, { title: "支出（元）", dataIndex: "expense", align: "right", render: formatCashDisplay }];
  const records = !state.data && !state.error ? <Spin aria-label="正在读取日记账" /> : state.data && <Table<CashEntry> className="cash-records-table" sticky={sticky} onRow={row => clickableRow(() => openDetail(row.id))} rowKey="id" size="small" pagination={false} dataSource={state.data.items} scroll={{ x: "max-content" }} columns={[
      { title: "实际收付日期", dataIndex: "business_date", width: 116 },
      { title: "摘要", dataIndex: "summary", render: (value: string) => <Typography.Text className="cash-summary-cell" ellipsis={{ tooltip: value }}>{value}</Typography.Text> },
      { title: "收付款方", dataIndex: "payer", render: (value: string) => <Typography.Text className="cash-text-cell" ellipsis={{ tooltip: value || "未填写" }}>{value || "未填写"}</Typography.Text> },
      { title: "银行账户", dataIndex: "account_label", render: (value: string | null) => <Typography.Text className="cash-text-cell" ellipsis={{ tooltip: value ?? "未归属" }}>{value ?? "未归属"}</Typography.Text> },
      { title: "账户余额（元）", dataIndex: "account_balance", align: "right", render: formatCashDisplay },
      { title: "内部转账", dataIndex: "transfer_status", render: (value: string | null) => value === "PAIRED" || value === "ACTIVE" ? "已配对" : value === "IN_TRANSIT" ? "待配对" : "—" },
      { title: "资金用途", dataIndex: "purpose", render: cashPurposeLabel },
      ...amountColumns,
      { title: "变动前余额（元）", dataIndex: "balance_before", align: "right", render: (value: string | null, entry: CashEntry) => value == null ? balanceFallback(entry) : formatCashDisplay(value) },
      { title: "余额（元）", dataIndex: "balance", align: "right", render: (value: string | null, entry: CashEntry) => value == null ? balanceFallback(entry) : formatCashDisplay(value) },
      { title: "记账状态", dataIndex: "inclusion_state", render: (value: string | null, entry: CashEntry) => {
        if (value === "POSTED" && !canReadField(entry.field_access, "status")) return "无权限";
        return entry.status === "VOIDED" ? "已冲销" : inclusionLabels[value ?? ""] ?? "待核对";
      } },
      { title: "操作人", dataIndex: "recorded_actor_name", render: (value: string | null) => value || "未知" },
      { title: "已关联（元）", dataIndex: "allocated_amount", align: "right", render: formatCashDisplay },
      { title: "未关联（元）", dataIndex: "unallocated_amount", align: "right", render: formatCashDisplay },
      ...(query.category ? [{ title: "所选分类分配金额", dataIndex: "selected_category_amount", align: "right" as const, render: formatCashDisplay }] : []),
      { title: "关联情况", dataIndex: "allocation_status", render: (value: string, entry: CashEntry) => {
        if (entry.status === "VOIDED") return entry.allocations.length ? <Tag>历史关联</Tag> : "—";
        return <Tag color={statusColors[value]}>{statusLabels[value] ?? value}</Tag>;
      } },
      { title: "状态", dataIndex: "status", width: 84, render: (_: unknown, entry: CashEntry) => entry.status === "VOIDED" ? "已作废" : entry.is_opening ? "期初" : "有效" },
      { title: "登记时间", dataIndex: "created_at", render: formatDateTime, width: 170 },
      { title: "操作", width: 100, fixed: screens.md ? "right" : undefined, render: (_: unknown, entry: CashEntry) => <Button type="link" onClick={() => openDetail(entry.id)}>查看明细</Button> },
      ]} locale={{ emptyText: "没有符合条件的记录" }} />;
  const detailDialog = detail !== undefined && <CashDetail approvalContext={approvalContext} entryId={detail} canManage={canManage} readOnly={readOnly} open={detailOpen} onClose={() => setDetailOpen(false)} afterClose={restoreFocus} onChanged={changed} />;
  if (pager) return <>
    <ScrollListNotices>{failure}</ScrollListNotices>
    {records}
    {state.data && ledgerSlot(pager, <>
      <Pagination size="small" current={page} total={state.data.total} pageSize={20} showSizeChanger={false} onChange={setPage} />
      <span className="erp-scroll-list-total">共 {state.data.total} 条</span>
    </>)}
    {detailDialog}
  </>;
  return <div ref={fallback} className="cash-records-shell" tabIndex={-1}>
    <div className="cash-records-viewport" role="region" aria-label="日记账数据滚动区">
      {failure}
      {records}
    </div>
    {state.data && <Pagination className="cash-records-pagination" current={page} total={state.data.total} pageSize={20} showSizeChanger={false} onChange={setPage} />}
    {detailDialog}
  </div>;
}

export function CashDetail({ approvalContext, entryId, canManage, readOnly = false, currentBatchId, onClose, onChanged, open = true, afterClose }: {
  approvalContext?: { id: number; label: string }; open?: boolean; afterClose?: () => void; entryId: number; canManage: boolean; onClose: () => void; onChanged: () => void;
  /** Hides refund/repay/correction/review/transfer actions and points to the journal instead. */
  readOnly?: boolean;
  /** Import batch already on screen; its own entries do not link back to it. */
  currentBatchId?: number;
}) {
  const state = useCashResource(useCallback((signal) => cashApi.detail(entryId, signal), [entryId]), String(entryId));
  const [append, setAppend] = useState(false);
  const [sourceBatch, setSourceBatch] = useState<number>();
  const [correction, setCorrection] = useState<{ allocation: CashEntry["allocations"][number]; unlink: boolean }>();
  const entry = state.data;
  const voided = entry?.status === "VOIDED" && canReadField(entry.field_access, "status");
  const changed = () => { state.reload(); onChanged(); };
  return <Modal
    title="收支详情"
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
      <Space wrap style={{ marginBottom: 16 }}>
        <Typography.Title level={3} style={{ margin: 0 }}>{canReadField(entry.field_access, "income") && canReadField(entry.field_access, "expense") ? (cashCents(entry.expense) ?? 0n) > 0n ? `支出 ¥${formatCashDisplay(entry.expense)}` : `收入 ¥${formatCashDisplay(entry.income)}` : "金额不可查看"}</Typography.Title>
        {canReadField(entry.field_access, "business_date") && <Typography.Text type="secondary">{entry.business_date}</Typography.Text>}
        {voided && <Tag>已作废</Tag>}
        {!voided && canReadField(entry.field_access, "inclusion_state") && entry.inclusion_state && entry.inclusion_state !== "POSTED" && <Tag>{inclusionLabels[entry.inclusion_state] ?? "待核对"}</Tag>}
        {canReadField(entry.field_access, "is_opening") && entry.is_opening && <Tag>期初余额</Tag>}
        {canReadField(entry.field_access, "transfer_status") && entry.transfer_status && <Tag>{entry.transfer_status === "IN_TRANSIT" ? "待配对" : ["PAIRED", "ACTIVE"].includes(entry.transfer_status) ? "内部转账" : "转账待核对"}</Tag>}
      </Space>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}><Space wrap style={{ marginBottom: 16 }}>{canManage && !entry.transfer_status && ["MANUAL", "INVOICE_LEDGER", "BANK_IMPORT"].includes(entry.source_kind ?? "") && entry.status === "ACTIVE" && !entry.is_opening && (cashCents(entry.unallocated_amount) ?? 0n) > 0n && <Button type="primary" onClick={() => setAppend(true)}>关联业务</Button>}</Space>
      {!readOnly && <CashTransferAction entry={entry} onChanged={changed} onDenied={state.deny} />}
      {!readOnly && <CashEntryActions entry={entry} onChanged={changed} onDenied={state.deny} />}</div>
      {readOnly && (entry.can_refund || entry.can_repay || entry.can_correct || entry.can_review_history || entry.can_manage_transfer) && <Alert type="info" showIcon style={{ marginBottom: 16 }} title="此处仅供查看；如需退款、更正、核对或关联转账，请到“日记账”处理。" />}
      {!voided && entry.source_kind === "LEGACY" && !entry.inclusion_state && <Tag>待核对</Tag>}
      <Descriptions column={{ xs: 1, sm: 2 }} bordered size="small" items={financeItems(entry.field_access, { account: "account_label", accountBalance: "account_balance", purpose: "purpose", payer: "payer", summary: "summary" }, [
        { key: "payer", label: "收付款方", children: entry.payer || "未填写" },
        { key: "purpose", label: "资金用途", children: cashPurposeLabel(entry.purpose) },
        { key: "summary", label: "摘要", span: "filled" as const, children: entry.summary },
        { key: "account", label: "银行账户", children: entry.account_label ?? "未归属" },
        { key: "accountBalance", label: "本笔后余额（元）", children: entry.account_balance == null ? balanceFallback(entry) : formatCashDisplay(entry.account_balance) },
      ])} />
      <Typography.Title level={5}>关联业务</Typography.Title>
      {entry.allocations.length ? <CashAllocationTable rows={entry.allocations} label="关联业务" reversed={voided} actions={canManage && entry.bank_account_id != null && entry.status === "ACTIVE" && entry.inclusion_state === "POSTED" && !entry.is_opening && !entry.original_entry_id && !entry.transfer_status && ["MANUAL", "INVOICE_LEDGER", "BANK_IMPORT"].includes(entry.source_kind ?? "") && (cashCents(entry.expense) ?? 0n) > 0n && ["allocation_amount", "finance_approval_id", "reason"].every(key => canEditField(entry.field_access, key)) ? allocation => allocation.finance_approval_id ? <Space><Button onClick={() => setCorrection({ allocation, unlink: false })}>修改关联</Button><Button onClick={() => setCorrection({ allocation, unlink: true })}>解除关联</Button></Space> : null : undefined} /> : <Typography.Text type="secondary">暂无关联</Typography.Text>}
      {entry.allocations.length > 0 && <Descriptions column={{ xs: 1, sm: 2 }} items={financeItems(entry.field_access, { allocated: "allocated_amount", unallocated: "unallocated_amount" }, [
        { key: "allocated", label: voided ? "原已关联（元）" : "已关联（元）", children: formatCashDisplay(entry.allocated_amount) },
        { key: "unallocated", label: voided ? "原未关联（元）" : "未关联（元）", children: formatCashDisplay(entry.unallocated_amount) },
      ])} />}
      <Descriptions column={{ xs: 1, sm: 2 }} style={{ marginTop: 16 }} items={[
        ...(entry.evidence_reference && canReadField(entry.field_access, "evidence_reference") ? [{ key: "evidence", label: "收付凭证", children: entry.evidence_reference }] : []),
        ...(entry.transaction_reference && canReadField(entry.field_access, "transaction_reference") ? [{ key: "reference", label: "交易凭证号", children: entry.transaction_reference }] : []),
        ...(entry.remarks && canReadField(entry.field_access, "remarks") ? [{ key: "remarks", label: "备注", span: "filled" as const, children: entry.remarks }] : []),
      ]} />
      {/* Opened in place: a link would leave this dialog, and /finance/banking reads `batch` only on first mount. */}
      {canReadField(entry.field_access, "source_kind") && entry.bank_import_batch_id != null && entry.bank_import_batch_id !== currentBatchId && <Button type="link" style={{ paddingInline: 0 }} onClick={() => setSourceBatch(entry.bank_import_batch_id ?? undefined)}>查看来源</Button>}
      {sourceBatch != null && <BankImportDetail id={sourceBatch} onClose={() => setSourceBatch(undefined)} onChanged={changed} />}
      {correction && <CashJournalEditor key={`${entry.id}:${entry.version}:${correction.allocation.id}`} open entry={entry} allocation={correction.allocation} unlink={correction.unlink} canManage={canManage} onClose={() => setCorrection(undefined)} onSaved={changed} onDenied={state.deny} />}
      {append && <CashJournalEditor key={`${entry.id}:${entry.version}`} approvalContext={approvalContext} open entry={entry} canManage={canManage} onClose={() => setAppend(false)} onSaved={changed} onDenied={state.deny} />}
    </>}
  </Modal>;
}
