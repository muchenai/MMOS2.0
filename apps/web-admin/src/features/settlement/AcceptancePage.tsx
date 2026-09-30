import { useCallback, useState } from "react";
import { Button, Descriptions, Input, Space, Table, Tag } from "antd";
import { EntityListPage } from "@mmos/ui";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { settlementApi, type Acceptance } from "./api";
import { AcceptanceActions, AcceptanceEditor } from "./AcceptanceActions";
import { ProjectSelect } from "./ProjectSelect";
const labels: Record<string, string> = { DRAFT: "草稿", SUBMITTED: "待内部审核", INTERNAL_APPROVED: "待客户确认", NEEDS_CHANGES: "返工中", ACCEPTED: "客户已确认", VOIDED: "已作废" };
export function AcceptanceTable({ items, navigate, onChanged, onDenied }: { items: Acceptance[]; navigate: (path: string) => void; onChanged: () => void; onDenied: (error: Error) => void }) {
  return <Table<Acceptance> rowKey="acceptance_id" dataSource={items} pagination={false} scroll={{ x: 1100 }} expandable={{ expandedRowRender: (row) => <><Descriptions items={[
    { key: "scope", label: "交付范围", children: row.delivery_scope }, { key: "material", label: "交付材料", children: row.material_url || "—" }, { key: "evidence", label: "客户确认凭证", children: row.evidence_url || "—" }, { key: "date", label: "客户确认日期", children: row.confirmed_on || "—" },
  ]} /><Table rowKey="id" size="small" pagination={false} dataSource={row.revisions} columns={[{ title: "动作", dataIndex: "action" }, { title: "说明", dataIndex: "reason" }, { title: "时间", dataIndex: "recorded_at" }]} /></> }} columns={[
    { title: "项目", render: (_, row) => <Button type="link" onClick={() => navigate(`/projects/${row.project_id}`)}>{row.project_name}</Button> },
    { title: "批次 / 提交次数", render: (_, row) => `第 ${row.sequence} 批 · 第 ${row.submission_number} 次提交` },
    { title: "名称", dataIndex: "title" }, { title: "最终批次", render: (_, row) => row.is_final ? "是" : "否" },
    { title: "申报金额（CNY）", dataIndex: "amount" }, { title: "验收状态", render: (_, row) => <Tag>{labels[row.status] ?? row.status}</Tag> },
    { title: "操作", render: (_, row) => <AcceptanceActions batch={row} onChanged={onChanged} onDenied={onDenied} /> },
  ]} />;
}
export function AcceptancePage({ navigate, canCreate }: { navigate: (path: string) => void; canCreate: boolean }) {
  const [page, setPage] = useState(1); const [search, setSearch] = useState(""); const [projectId, setProjectId] = useState<number>();
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.acceptances({ search, project_id: projectId, offset: (page - 1) * 20, limit: 20 }, signal), [search, projectId, page]));
  return <EntityListPage title="验收管理" description="每批独立完成内部审核与客户确认；返工沿用批次编号并增加提交次数。">
    <Space wrap style={{ marginBottom: 16 }}><Input.Search placeholder="搜索验收批次" onSearch={(v) => { setSearch(v); setPage(1); }} /><ProjectSelect value={projectId} onChange={(v) => { setProjectId(v); setPage(1); }} /><Button onClick={state.reload}>刷新</Button>
      {canCreate && state.data && <AcceptanceEditor onChanged={state.reload} onDenied={state.deny} />}</Space>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><AcceptanceTable items={state.data.items} navigate={navigate} onChanged={state.reload} onDenied={state.deny} /><Space><Button disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</Button><span>第 {page} 页 · 共 {state.data.count} 条</span><Button disabled={page * 20 >= state.data.count} onClick={() => setPage(page + 1)}>下一页</Button></Space></>}
  </EntityListPage>;
}
