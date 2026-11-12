import { FilePreviewLink } from "../../shared/files/FilePreviewLink";
import { useCallback, useState } from "react";
import { Alert, Button, Descriptions, Drawer, Input, Modal, Pagination, Select, Space, Table, Tabs } from "antd";
import { CommercialWorkbench, ProjectNameCell, clickableRow } from "@mmos/ui";
import { usePilotFilters } from "../../shared/navigation/pilotNavigation";
import { FileTextOutlined, PlusOutlined } from "@ant-design/icons";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { settlementApi, type Acceptance } from "./api";
import { AcceptanceActions } from "./AcceptanceActions";
import { AcceptanceV2Actions, AcceptanceV2Editor } from "./AcceptanceV2";
import { api } from "../projects/api";
import { safeLink } from "../projects/fieldDefinitions";
import { AcceptanceHistory } from "./AcceptanceHistory";
import { ProjectSelect } from "./ProjectSelect";
import type { Capabilities } from "../projects/api";
import { canUseObjectAction } from "../projects/permissions";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { BillingApplications, BillingCandidates } from "./BillingApplications";
import { updateFinanceQuery } from "../../shared/navigation/financeNavigation";
import { AcceptanceDetailPage } from "./AcceptanceDetailPage";
import { handoffFailureMessage } from "./handoffMessage";
const materialLink = (value: string) => value && safeLink(value) ? <a href={value} target="_blank" rel="noreferrer">打开资料</a> : "—";
const labels: Record<string, string> = { DRAFT: "草稿", SUBMITTED: "待审核", INTERNAL_APPROVED: "待客户确认", NEEDS_CHANGES: "已退回", WITHDRAWN: "已撤回", PROCESSING: "财务交接中", ACCEPTED: "已生效", VOIDED: "已作废" };
const invoiceLabels: Record<string, string> = { ADJUSTMENT_PENDING: "差额待处理", NOT_APPLICABLE: "未产生开票事项", PENDING: "待开票", COMPLETED: "已处理", UNINVOICED: "待开票", PARTIAL: "部分开票", INVOICED: "已开票", NO_INVOICE_REQUIRED: "无需开票", HIDDEN: "无权查看" };
const receiptLabels: Record<string, string> = { ADJUSTMENT_PENDING: "差额待处理", NOT_APPLICABLE: "暂无", UNPAID: "未到账", PARTIAL: "部分到账", PAID: "已到账", HIDDEN: "无权查看" };
const billingLabels: Record<string, string> = { PENDING: "待财务处理", COMPLETED: "已处理" };
export function AcceptanceTable({ items, capabilities, navigate, onChanged, onDenied, projectScoped = false, onSelect }: { items: Acceptance[]; capabilities?: Capabilities; navigate: (path: string) => void; onChanged: () => void; onDenied: (error: Error) => void; projectScoped?: boolean; onSelect?: (id: number) => void }) {
  const [selectedId, setSelectedId] = useState<number>();
  const selected = items.find((row) => row.acceptance_id === selectedId);
  if (selectedId !== undefined && !selected) setSelectedId(undefined);
  return <><Table<Acceptance> tableLayout="fixed" onRow={(row) => clickableRow(() => onSelect ? onSelect(row.acceptance_id) : setSelectedId(row.acceptance_id))} rowKey="acceptance_id" dataSource={items} pagination={false} scroll={{ x: projectScoped ? 1320 : 1600 }} columns={[
    ...(!projectScoped ? [{ title: "项目", width: 280, render: (_: unknown, row: Acceptance) => <ProjectNameCell name={row.project_name} subtitle={row.project_code} icon={<FileTextOutlined />} onClick={() => onSelect ? onSelect(row.acceptance_id) : navigate(`/projects/${row.project_id}`)} /> }] : []),
    { title: "验收编号 / 批次", width: 210, ellipsis: true, render: (_, row) => row.workflow_version === 2 ? `${row.acceptance_no || "提交后生成"} · 第 ${row.sequence} 批` : `第 ${row.sequence} 批 · 第 ${row.submission_number} 次提交` },
    { title: "名称", width: 180, ellipsis: true, dataIndex: "title" },
    { title: "类型", width: 80, render: (_, row) => row.is_final ? "最终" : "阶段" },
    { title: "周期", width: 220, render: (_, row) => row.workflow_version === 2 ? `${row.period_start || "—"} 至 ${row.period_end || "—"}` : "历史流程" },
    { title: "申报金额（CNY）", width: 160, dataIndex: "amount" }, { title: "验收状态", width: 130, render: (_, row) => <EnumTag domain="acceptance" value={row.status} label={row.workflow_version === 1 && row.status === "SUBMITTED" ? "待内部审核" : row.workflow_version === 1 && row.status === "ACCEPTED" ? "客户已确认" : labels[row.status] ?? row.status} /> },
    { title: "项目状态", width: 120, dataIndex: "project_status", render: (value: string) => <EnumTag domain="project" value={value} /> },
    { title: "开票结果", width: 130, render: (_, row) => row.workflow_version === 2 ? invoiceLabels[row.invoice_status] ?? row.invoice_status ?? "—" : "历史流程" },
    { title: "操作", width: 260, render: (_, row) => <Space wrap><Button type="link" onClick={() => onSelect ? onSelect(row.acceptance_id) : setSelectedId(row.acceptance_id)}>查看详情</Button>{row.workflow_version === 2 ? <AcceptanceV2Actions navigate={navigate} batch={row} onChanged={onChanged} onDenied={onDenied} /> : <AcceptanceActions capabilities={capabilities} batch={row} onChanged={onChanged} onDenied={onDenied} />}</Space> },
  ]} />
    <Drawer title={selected ? `第 ${selected.sequence} 批 · ${selected.title}` : "验收详情"} open={!!selected} onClose={() => setSelectedId(undefined)} destroyOnHidden size="large" styles={{ wrapper: { maxWidth: "100vw" }, body: { overflowWrap: "anywhere" } }}>
      {selected && <><Descriptions column={1} items={[
        ...(selected.workflow_version === 2 ? [
          { key: "no", label: "验收编号", children: selected.acceptance_no || "提交后生成" },
          { key: "period", label: "验收周期", children: `${selected.period_start || "—"} 至 ${selected.period_end || "—"}` },
          { key: "quantity", label: "数据量", children: selected.quantity_description || "—" },
          { key: "screenshot", label: "验收截图", children: selected.evidence_file_id ? <FilePreviewLink fileId={selected.evidence_file_id} label="查看截图" /> : "—" },
          { key: "document", label: "验收文件", children: selected.acceptance_file_id ? <FilePreviewLink fileId={selected.acceptance_file_id} label="查看文件" /> : materialLink(selected.acceptance_url) },
          { key: "remarks", label: "备注", children: selected.remarks || "—" },
          { key: "handoff", label: "财务交接", children: selected.billing_error_code ? handoffFailureMessage(selected.billing_error_code) : selected.billing_request_status ? billingLabels[selected.billing_request_status] ?? selected.billing_request_status : "尚未交接" },
          { key: "invoice", label: "开票状态", children: invoiceLabels[selected.invoice_status] ?? selected.invoice_status },
          { key: "receipt", label: "到账状态", children: receiptLabels[selected.receipt_status] ?? selected.receipt_status },
        ] : [
          { key: "evidence", label: "客户确认凭证", children: materialLink(selected.evidence_url) },
          { key: "date", label: "客户确认日期", children: selected.confirmed_on || "—" },
        ]),
        { key: "scope", label: "交付范围", children: selected.delivery_scope },
        { key: "material", label: "交付材料", children: materialLink(selected.material_url) },
        { key: "final", label: "最终批次", children: selected.is_final ? "是" : "否" },
      ]} />{canUseObjectAction(capabilities, "annotation.view_acceptance_history", selected.can_view_history) && <AcceptanceHistory revisions={selected.revisions} />}</>}
    </Drawer>
  </>;
}
function CreateForSelectedProject({ projectId, capabilities, onCancel, onChanged, onDenied }: { projectId: number; capabilities?: Capabilities; onCancel: () => void; onChanged: () => void; onDenied: (error: Error) => void }) {
  const granular = capabilities?.permissions_mode === "GRANULAR";
  const state = useResource(useCallback(async (signal: AbortSignal) => { const [project, summary] = await Promise.all([api.project(projectId, signal), granular ? Promise.resolve(null) : settlementApi.summary(projectId, signal)]); return { project, summary }; }, [projectId, granular]));
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  if (!(granular ? capabilities?.operations?.["annotation.create_acceptance"] && state.data.project.can_create_acceptance : state.data.summary?.can_create_acceptance)) return <Alert type="warning" title="该项目当前不可发起验收，请重新选择项目。" />;
  return <AcceptanceV2Editor autoOpen onCancel={onCancel} canViewSummary={canUseObjectAction(capabilities, "annotation.view_settlement_summary", state.data.project.can_view_settlement_summary === true)} canSubmit={!granular || capabilities?.operations?.["annotation.submit_acceptance"] === true} projectId={projectId} projectSource={state.data.project} acceptanceSource={state.data.summary?.acceptance_source} onChanged={onChanged} onDenied={onDenied} />;
}
function AcceptanceReviewList({ capabilities, navigate, canCreate, canView = true }: { capabilities?: Capabilities; canView?: boolean; navigate: (path: string) => void; canCreate: boolean }) {
  const [filters, setFilters] = usePilotFilters("acceptances");
  const { page, search, projectId, status, stage } = filters;
  const [searchInput, setSearchInput] = useState(search);
  const [selected, setSelected] = useState<number>();
  const [creating, setCreating] = useState(false);
  const [createProject, setCreateProject] = useState<number>();
  const state = useResource(useCallback((signal: AbortSignal) => canView ? settlementApi.acceptances({ search, project_id: projectId, status, stage, offset: (page - 1) * 20, limit: 20 }, signal) : Promise.resolve(null), [search, projectId, status, stage, page, canView]), { refreshOnPermissionsChanged: true });
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); setSelected(undefined); setCreating(false); state.reload(); }
  if ((state.error && (selected !== undefined || creating)) || (!canView && selected !== undefined)) { setSelected(undefined); setCreating(false); setCreateProject(undefined); }
  const summary = state.data?.summary;
  const sum = (...keys: string[]) => summary ? keys.reduce((total, key) => total + (summary[key] ?? 0), 0) : undefined;
  if (selected !== undefined) return <AcceptanceDetailPage navigate={navigate} capabilities={capabilities} id={selected} onBack={() => { setSelected(undefined); state.reload(); }} onDenied={state.deny} />;
  return <CommercialWorkbench title="验收管理" description="发起阶段或最终验收，审核生效后，由 PMO 安排开票申请。阶段验收不结束项目。"
    actions={<Space>{canCreate && !state.error && (!canView || state.data) && <Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => { setCreateProject(undefined); setCreating(true); }}>发起验收</Button>}</Space>}
    stats={[{ label: "待审核", value: sum("SUBMITTED", "INTERNAL_APPROVED", "PROCESSING") }, { label: "待修改", value: sum("DRAFT", "NEEDS_CHANGES", "WITHDRAWN") }, { label: "已通过", value: sum("ACCEPTED") }]}
    tabs={{ activeKey: stage, onChange: key => { setFilters(previous => ({ ...previous, stage: key as typeof stage, status: undefined, page: 1 })); }, items: [{ key: "ALL", label: "全部" }, { key: "REVIEW", label: "待审核" }, { key: "CHANGES", label: "待修改" }, { key: "ACCEPTED", label: "已通过" }] }}
    toolbar={<><Input.Search placeholder="搜索验收编号、项目、客户、PM" allowClear value={searchInput} onChange={event => setSearchInput(event.target.value)} onSearch={(v) => { setSearchInput(v.trim()); setFilters(previous => ({ ...previous, search: v.trim(), page: 1 })); }} /><ProjectSelect value={projectId} onChange={(v) => { setFilters(previous => ({ ...previous, projectId: v, page: 1 })); }} /><Select aria-label="验收状态" placeholder="全部状态" allowClear value={status} style={{ minWidth: 140 }} onChange={(value) => { setFilters(previous => ({ ...previous, status: value, stage: "ALL", page: 1 })); }} options={Object.entries(labels).map(([value, label]) => ({ value, label }))} /></>}>
    {state.error ? <ResourceState error={state.error} reload={state.reload} /> : !canView ? <Alert type="info" title="可发起验收，但无权查看验收列表。" /> : !state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><AcceptanceTable capabilities={capabilities} items={state.data.items} navigate={navigate} onChanged={state.reload} onDenied={state.deny} onSelect={capabilities?.permissions_mode === "GRANULAR" ? undefined : setSelected} /><Pagination current={page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={value => setFilters(previous => ({ ...previous, page: value }))} /></>}
    {!state.error && creating && createProject === undefined && <Modal width={720} title="选择验收项目" open={!canView || !!state.data} onCancel={() => setCreating(false)} footer={null} destroyOnHidden><ProjectSelect purpose="acceptance" value={createProject} onChange={setCreateProject} /></Modal>}
    {!state.error && creating && createProject !== undefined && <CreateForSelectedProject capabilities={capabilities} key={createProject} projectId={createProject} onCancel={() => { setCreating(false); setCreateProject(undefined); }} onChanged={() => { setCreating(false); setCreateProject(undefined); state.reload(); }} onDenied={state.deny} />}

  </CommercialWorkbench>;
}

export function AcceptancePage(props: { capabilities?: Capabilities; canView?: boolean; navigate: (path: string) => void; canCreate: boolean }) {
  const [active, setActive] = useState(() => { const value = new URLSearchParams(window.location.search).get("billing_tab"); return value && ["review", "candidates", "applications"].includes(value) ? value : "review"; });
  const manage = props.capabilities?.operations?.["annotation.manage_billing_applications"] === true;
  if (!manage) return <AcceptanceReviewList {...props} />;
  return <Tabs activeKey={active} onChange={key => { setActive(key); updateFinanceQuery({ billing_tab: key }); }} destroyOnHidden items={[
    { key: "review", label: "验收审核", children: <AcceptanceReviewList {...props} /> },
    { key: "candidates", label: "待安排开票", children: <BillingCandidates allowed={manage} navigate={props.navigate} /> },
    { key: "applications", label: "PMO 开票申请", children: <BillingApplications navigate={props.navigate} /> },
  ]} />;
}
