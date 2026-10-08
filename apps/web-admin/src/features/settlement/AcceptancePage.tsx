import { useCallback, useState } from "react";
import { Button, Descriptions, Drawer, Input, Space, Table, Tag } from "antd";
import { EntityListPage } from "@mmos/ui";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { settlementApi, type Acceptance } from "./api";
import { AcceptanceActions, AcceptanceEditor } from "./AcceptanceActions";
import { safeLink } from "../projects/fieldDefinitions";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { ProjectSelect } from "./ProjectSelect";
import type { Capabilities } from "../projects/api";
import { canUseObjectAction } from "../projects/permissions";
const actions: Record<string, string> = { CREATE: "新建批次", UPDATE: "修改批次", SUBMIT: "提交验收", APPROVE: "内部审核通过", REJECT: "内部审核退回", CONFIRM: "客户确认通过", CUSTOMER_REJECT: "客户退回", VOID: "作废批次" };
const materialLink = (value: string) => value && safeLink(value) ? <a href={value} target="_blank" rel="noreferrer">打开资料</a> : "—";
const labels: Record<string, string> = { DRAFT: "草稿", SUBMITTED: "待内部审核", INTERNAL_APPROVED: "待客户确认", NEEDS_CHANGES: "返工中", ACCEPTED: "客户已确认", VOIDED: "已作废" };
export function AcceptanceTable({ items, capabilities, navigate, onChanged, onDenied, projectScoped = false }: { items: Acceptance[]; capabilities?: Capabilities; navigate: (path: string) => void; onChanged: () => void; onDenied: (error: Error) => void; projectScoped?: boolean }) {
  const [selectedId, setSelectedId] = useState<number>();
  const selected = items.find((row) => row.acceptance_id === selectedId);
  if (selectedId !== undefined && !selected) setSelectedId(undefined);
  return <><Table<Acceptance> rowKey="acceptance_id" dataSource={items} pagination={false} scroll={{ x: projectScoped ? 850 : 1100 }} columns={[
    ...(!projectScoped ? [{ title: "项目", render: (_: unknown, row: Acceptance) => <Button type="link" onClick={() => navigate(`/projects/${row.project_id}`)}>{row.project_name}</Button> }] : []),
    { title: "批次 / 提交次数", render: (_, row) => `第 ${row.sequence} 批 · 第 ${row.submission_number} 次提交` },
    { title: "名称", dataIndex: "title" },
    ...(!projectScoped ? [{ title: "最终批次", render: (_: unknown, row: Acceptance) => row.is_final ? "是" : "否" }] : []),
    { title: "申报金额（CNY）", dataIndex: "amount" }, { title: "验收状态", render: (_, row) => <Tag>{labels[row.status] ?? row.status}</Tag> },
    { title: "操作", render: (_, row) => <Space wrap><Button onClick={() => setSelectedId(row.acceptance_id)}>查看详情</Button><AcceptanceActions capabilities={capabilities} batch={row} onChanged={onChanged} onDenied={onDenied} /></Space> },
  ]} />
    <Drawer title={selected ? `第 ${selected.sequence} 批 · ${selected.title}` : "验收详情"} open={!!selected} onClose={() => setSelectedId(undefined)} destroyOnHidden size="large">
      {selected && <><Descriptions column={1} items={[
        { key: "scope", label: "交付范围", children: selected.delivery_scope },
        { key: "material", label: "交付材料", children: materialLink(selected.material_url) },
        { key: "evidence", label: "客户确认凭证", children: materialLink(selected.evidence_url) },
        { key: "date", label: "客户确认日期", children: selected.confirmed_on || "—" },
        { key: "final", label: "最终批次", children: selected.is_final ? "是" : "否" },
      ]} />{canUseObjectAction(capabilities, "annotation.view_acceptance_history", selected.can_view_history) && <Table aria-label="验收修订记录" rowKey="id" size="small" pagination={false} dataSource={selected.revisions} columns={[{ title: "动作", dataIndex: "action", render: (value: string) => actions[value] ?? value }, { title: "说明", dataIndex: "reason" }, { title: "时间", dataIndex: "recorded_at", render: formatDateTime }]} />}</>}
    </Drawer>
  </>;
}
export function AcceptancePage({ capabilities, navigate, canCreate, canView = true }: { capabilities?: Capabilities; navigate: (path: string) => void; canCreate: boolean; canView?: boolean }) {
  const [page, setPage] = useState(1); const [search, setSearch] = useState(""); const [projectId, setProjectId] = useState<number>();
  const state = useResource(useCallback((signal: AbortSignal) => canView ? settlementApi.acceptances({ search, project_id: projectId, offset: (page - 1) * 20, limit: 20 }, signal) : Promise.resolve(null), [search, projectId, page, canView]));
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  return <EntityListPage title="验收管理" description="每批独立完成内部审核与客户确认；返工沿用批次编号并增加提交次数。">
    <Space wrap style={{ marginBottom: 16 }}>{canView && <><Input.Search placeholder="搜索验收批次" onSearch={(v) => { setSearch(v); setPage(1); }} /><ProjectSelect value={projectId} onChange={(v) => { setProjectId(v); setPage(1); }} /><Button onClick={state.reload}>刷新</Button></>}
      {canCreate && !state.error && (!canView || state.data) && <AcceptanceEditor allowed={canCreate} onChanged={state.reload} onDenied={state.deny} />}</Space>
    {canView && (!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><AcceptanceTable capabilities={capabilities} items={state.data.items} navigate={navigate} onChanged={state.reload} onDenied={state.deny} /><Space><Button disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</Button><span>第 {page} 页 · 共 {state.data.count} 条</span><Button disabled={page * 20 >= state.data.count} onClick={() => setPage(page + 1)}>下一页</Button></Space></>)}
    {!canView && state.error && <ResourceState error={state.error} reload={state.reload} />}
  </EntityListPage>;
}
