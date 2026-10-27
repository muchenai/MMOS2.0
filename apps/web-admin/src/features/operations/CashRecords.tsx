import { useCallback, useState } from "react";
import { Alert, Button, Collapse, Descriptions, Drawer, Pagination, Space, Spin, Table, Tag, Typography } from "antd";
import { cashApi, type CashEntry, type CashEntriesQuery } from "./cashApi";
import { CashJournalEditor, CashVoidButton } from "./CashJournalEditor";
import { useCashResource } from "./useCashResource";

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
    {!state.data && !state.error ? <Spin aria-label="正在读取日记账" /> : state.data && <><Table<CashEntry> rowKey="id" size="small" pagination={false} dataSource={state.data.items} scroll={{ x: 1000 }} columns={[
      { title: "业务日期", dataIndex: "business_date", width: 116 }, { title: "摘要", dataIndex: "summary", ellipsis: true }, { title: "收付款人", dataIndex: "payer", render: (value: string) => value || "未填写" },
      { title: "收入（元）", dataIndex: "income", align: "right" }, { title: "支出（元）", dataIndex: "expense", align: "right" },
      ...(query.category ? [{ title: "所选分类分配金额", dataIndex: "selected_category_amount", align: "right" as const }] : []),
      { title: "关联情况", dataIndex: "allocation_status", render: (value: string) => <Tag color={value === "pending_check" ? "orange" : undefined}>{statusLabels[value] ?? value}</Tag> },
      { title: "状态", render: (_: unknown, entry: CashEntry) => entry.status === "VOIDED" ? "已作废" : entry.is_opening ? "期初" : "有效" },
      { title: "操作", render: (_: unknown, entry: CashEntry) => <Button type="link" onClick={() => setDetail(entry.id)}>查看明细</Button> },
    ]} locale={{ emptyText: "当前条件没有登记记录；不代表已核实零业务。" }} /><Pagination current={page} total={state.data.total} pageSize={20} showSizeChanger={false} onChange={setPage} style={{ marginTop: 16 }} /></>}
    {detail !== undefined && <CashDetail entryId={detail} canManage={canManage} onClose={() => setDetail(undefined)} onChanged={changed} />}
  </>;
}

export function CashDetail({ entryId, canManage, onClose, onChanged }: { entryId: number; canManage: boolean; onClose: () => void; onChanged: () => void }) {
  const state = useCashResource(useCallback((signal) => cashApi.detail(entryId, signal), [entryId]), String(entryId));
  const [edit, setEdit] = useState<CashEntry>();
  const entry = state.data;
  const changed = () => { state.reload(); onChanged(); };
  return <Drawer title={`日记账 #${entryId}`} open onClose={onClose} size={760} aria-label={`日记账 #${entryId}`}>
    {state.error && <Alert type="error" title={state.error.message} />}
    {!entry && !state.error && <Spin />}
    {entry && <>
      <Space style={{ marginBottom: 16 }}>{canManage && entry.status === "ACTIVE" && <><Button onClick={() => setEdit(entry)}>更正流水</Button><CashVoidButton entry={entry} onSaved={changed} onDenied={state.deny} /></>}<Tag>版本 {entry.version}</Tag><Tag>{entry.status === "VOIDED" ? "已作废" : "有效"}</Tag></Space>
      <Descriptions column={1} bordered size="small" items={[
        { key: "date", label: "业务发生日期", children: entry.business_date }, { key: "summary", label: "摘要", children: entry.summary }, { key: "payer", label: "收付款人", children: entry.payer || "未填写" },
        { key: "income", label: "收入（元）", children: entry.income }, { key: "expense", label: "支出（元）", children: entry.expense }, { key: "opening", label: "期初记录", children: entry.is_opening ? "是，排除实际收支" : "否" }, { key: "remarks", label: "备注", children: entry.remarks || "—" },
      ]} />
      <Typography.Title level={5}>业务分配 · {statusLabels[entry.allocation_status]}</Typography.Title>
      <Table rowKey="id" size="small" pagination={false} dataSource={entry.allocations} scroll={{ x: 420 }} columns={[{ title: "关联类型", dataIndex: "category", render: (value: string) => value || "其他已关联" }, { title: "关联对象", dataIndex: "object_key" }, { title: "分配金额（元）", dataIndex: "amount", align: "right" }]} />
      <Typography.Title level={5}>操作历史</Typography.Title>
      <Collapse items={(entry.history ?? []).map((revision) => ({ key: revision.version, label: `版本 ${revision.version} · ${revision.action === "created" ? "登记" : revision.action === "updated" ? "更正" : "作废"} · 操作者 #${revision.actor_id} · ${new Date(revision.created_at).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai" })}`, children: <><Typography.Paragraph>{revision.reason || "—"}</Typography.Paragraph><Descriptions column={1} items={[{ key: "summary", label: "摘要", children: revision.snapshot.summary }, { key: "date", label: "业务日期", children: revision.snapshot.business_date }, { key: "payer", label: "收付款人", children: revision.snapshot.payer || "未填写" }, { key: "income", label: "收入", children: revision.snapshot.income }, { key: "expense", label: "支出", children: revision.snapshot.expense }, { key: "remarks", label: "备注", children: revision.snapshot.remarks || "—" }]} /><Table rowKey="id" pagination={false} dataSource={revision.snapshot.allocations} columns={[{ title: "关联类型", dataIndex: "category" }, { title: "关联对象", dataIndex: "object_key" }, { title: "分配金额", dataIndex: "amount" }]} /></> }))} />
      {edit && <CashJournalEditor open entry={edit} canManage={canManage} onClose={() => setEdit(undefined)} onSaved={changed} onDenied={state.deny} />}
    </>}
  </Drawer>;
}
