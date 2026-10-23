import { useCallback, useState } from "react";
import { Alert, Button, Descriptions, Drawer, Input, Modal, Pagination, Select, Space, Table } from "antd";
import { CommercialWorkbench } from "@mmos/ui";
import { FileTextOutlined, PlusOutlined } from "@ant-design/icons";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { settlementApi, type Acceptance } from "./api";
import { AcceptanceActions, AcceptanceEditor } from "./AcceptanceActions";
import { AcceptanceV2Actions, AcceptanceV2Editor } from "./AcceptanceV2";
import { api } from "../projects/api";
import { safeLink } from "../projects/fieldDefinitions";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { ProjectSelect } from "./ProjectSelect";
import type { Capabilities } from "../projects/api";
import { canUseObjectAction } from "../projects/permissions";
import { EnumTag } from "../../shared/presentation/EnumTag";
import type { Schema } from "../projects/api";
import { AcceptanceGroups } from "./AcceptanceGroups";
import { AcceptanceDetailPage } from "./AcceptanceDetailPage";
const actions: Record<string, string> = { CREATE: "新建批次", UPDATE: "修改批次", SUBMIT: "提交验收", APPROVE: "审核通过", REJECT: "审核退回", CONFIRM: "客户确认通过", CUSTOMER_REJECT: "客户退回", VOID: "作废批次", WITHDRAW: "撤回验收", RETRY_BILLING: "重试财务交接" };
const materialLink = (value: string) => value && safeLink(value) ? <a href={value} target="_blank" rel="noreferrer">打开资料</a> : "—";
const labels: Record<string, string> = { DRAFT: "草稿", SUBMITTED: "待审核", INTERNAL_APPROVED: "待客户确认", NEEDS_CHANGES: "已退回", WITHDRAWN: "已撤回", PROCESSING: "财务交接中", ACCEPTED: "已生效", VOIDED: "已作废" };
const invoiceLabels: Record<string, string> = { ADJUSTMENT_PENDING: "差额待处理", NOT_APPLICABLE: "未产生开票事项", PENDING: "待开票", COMPLETED: "已处理", UNINVOICED: "待开票", PARTIAL: "部分开票", INVOICED: "已开票", NO_INVOICE_REQUIRED: "无需开票", HIDDEN: "无权查看" };
const receiptLabels: Record<string, string> = { ADJUSTMENT_PENDING: "差额待处理", NOT_APPLICABLE: "暂无", UNPAID: "未到账", PARTIAL: "部分到账", PAID: "已到账", HIDDEN: "无权查看" };
const billingLabels: Record<string, string> = { PENDING: "待财务处理", COMPLETED: "已处理" };
export function AcceptanceTable({ items, capabilities, navigate, onChanged, onDenied, projectScoped = false, onSelect }: { items: Acceptance[]; capabilities?: Capabilities; navigate: (path: string) => void; onChanged: () => void; onDenied: (error: Error) => void; projectScoped?: boolean; onSelect?: (id: number) => void }) {
  const [selectedId, setSelectedId] = useState<number>();
  const selected = items.find((row) => row.acceptance_id === selectedId);
  if (selectedId !== undefined && !selected) setSelectedId(undefined);
  return <><Table<Acceptance> onRow={(row) => clickableRow(() => onSelect ? onSelect(row.acceptance_id) : setSelectedId(row.acceptance_id))} rowKey="acceptance_id" dataSource={items} pagination={false} scroll={{ x: projectScoped ? 850 : 1100 }} columns={[
    ...(!projectScoped ? [{ title: "项目", render: (_: unknown, row: Acceptance) => <button className="commercial-project-link" onClick={() => onSelect ? onSelect(row.acceptance_id) : navigate(`/projects/${row.project_id}`)}><FileTextOutlined className="commercial-project-icon" /><span><strong>{row.project_name}</strong><small>{row.project_code}</small></span></button> }] : []),
    { title: "验收编号 / 批次", render: (_, row) => row.workflow_version === 2 ? `${row.acceptance_no || "提交后生成"} · 第 ${row.sequence} 批` : `第 ${row.sequence} 批 · 第 ${row.submission_number} 次提交` },
    { title: "名称", dataIndex: "title" },
    { title: "类型", render: (_, row) => row.is_final ? "最终" : "阶段" },
    { title: "周期", render: (_, row) => row.workflow_version === 2 ? `${row.period_start || "—"} 至 ${row.period_end || "—"}` : "历史流程" },
    { title: "申报金额（CNY）", dataIndex: "amount" }, { title: "验收状态", render: (_, row) => <EnumTag domain="acceptance" value={row.status} label={row.workflow_version === 1 && row.status === "SUBMITTED" ? "待内部审核" : row.workflow_version === 1 && row.status === "ACCEPTED" ? "客户已确认" : labels[row.status] ?? row.status} /> },
    { title: "项目状态", dataIndex: "project_status", render: (value: string) => <EnumTag domain="project" value={value} /> },
    { title: "开票结果", render: (_, row) => row.workflow_version === 2 ? invoiceLabels[row.invoice_status] ?? row.invoice_status ?? "—" : "历史流程" },
    { title: "操作", render: (_, row) => <Space wrap><Button type="link" onClick={() => onSelect ? onSelect(row.acceptance_id) : setSelectedId(row.acceptance_id)}>查看详情</Button>{row.workflow_version === 2 ? <AcceptanceV2Actions batch={row} onChanged={onChanged} onDenied={onDenied} /> : <AcceptanceActions capabilities={capabilities} batch={row} onChanged={onChanged} onDenied={onDenied} />}</Space> },
  ]} />
    <Drawer title={selected ? `第 ${selected.sequence} 批 · ${selected.title}` : "验收详情"} open={!!selected} onClose={() => setSelectedId(undefined)} destroyOnHidden size="large">
      {selected && <><Descriptions column={1} items={[
        ...(selected.workflow_version === 2 ? [
          { key: "no", label: "验收编号", children: selected.acceptance_no || "提交后生成" },
          { key: "period", label: "验收周期", children: `${selected.period_start || "—"} 至 ${selected.period_end || "—"}` },
          { key: "quantity", label: "数据量", children: selected.quantity_description || "—" },
          { key: "screenshot", label: "验收截图", children: selected.evidence_file_id ? <a href={`/api/v1/integrations/files/${selected.evidence_file_id}/download`} target="_blank" rel="noreferrer">查看截图</a> : "—" },
          { key: "document", label: "验收文件", children: selected.acceptance_file_id ? <a href={`/api/v1/integrations/files/${selected.acceptance_file_id}/download`} target="_blank" rel="noreferrer">下载文件</a> : materialLink(selected.acceptance_url) },
          { key: "remarks", label: "备注", children: selected.remarks || "—" },
          { key: "handoff", label: "财务交接", children: selected.billing_error_code ? "交接失败，请重试" : selected.billing_request_status ? billingLabels[selected.billing_request_status] ?? selected.billing_request_status : "尚未交接" },
          { key: "invoice", label: "开票状态", children: invoiceLabels[selected.invoice_status] ?? selected.invoice_status },
          { key: "receipt", label: "到账状态", children: receiptLabels[selected.receipt_status] ?? selected.receipt_status },
        ] : [
          { key: "evidence", label: "客户确认凭证", children: materialLink(selected.evidence_url) },
          { key: "date", label: "客户确认日期", children: selected.confirmed_on || "—" },
        ]),
        { key: "scope", label: "交付范围", children: selected.delivery_scope },
        { key: "material", label: "交付材料", children: materialLink(selected.material_url) },
        { key: "final", label: "最终批次", children: selected.is_final ? "是" : "否" },
      ]} />{canUseObjectAction(capabilities, "annotation.view_acceptance_history", selected.can_view_history) && <Table aria-label="验收修订记录" rowKey="id" size="small" pagination={false} dataSource={selected.revisions} columns={[{ title: "动作", dataIndex: "action", render: (value: string) => actions[value] ?? value }, { title: "说明", dataIndex: "reason" }, { title: "时间", dataIndex: "recorded_at", render: formatDateTime }]} />}</>}
    </Drawer>
  </>;
}
function CreateForSelectedProject({ projectId, capabilities, onChanged, onDenied }: { projectId: number; capabilities?: Capabilities; onChanged: () => void; onDenied: (error: Error) => void }) {
  const granular = capabilities?.permissions_mode === "GRANULAR";
  const state = useResource(useCallback(async (signal: AbortSignal) => { const [project, summary] = await Promise.all([api.project(projectId, signal), granular ? Promise.resolve(null) : settlementApi.summary(projectId, signal)]); return { project, summary }; }, [projectId, granular]));
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  if (!(granular ? capabilities?.operations?.["annotation.create_acceptance"] && state.data.project.can_create_acceptance : state.data.summary?.can_create_acceptance)) return <Alert type="warning" title="该项目当前不可发起验收，请重新选择项目。" />;
  return state.data.project.commercial_workflow_version === 2 ? <AcceptanceV2Editor canSubmit={!granular || capabilities?.operations?.["annotation.submit_acceptance"] === true} projectId={projectId} projectSource={state.data.project} acceptanceSource={state.data.summary?.acceptance_source} onChanged={onChanged} onDenied={onDenied} /> : <AcceptanceEditor projectId={projectId} onChanged={onChanged} onDenied={onDenied} />;
}
export function AcceptancePage({ capabilities, navigate, canCreate, canView = true }: { capabilities?: Capabilities; canView?: boolean; navigate: (path: string) => void; canCreate: boolean }) {
  const [page, setPage] = useState(1); const [search, setSearch] = useState(""); const [projectId, setProjectId] = useState<number>(); const [status, setStatus] = useState<Schema["AcceptanceStatus"]>();
  const [stage, setStage] = useState<"ALL" | "REVIEW" | "CHANGES" | "ACCEPTED">("ALL");
  const [selected, setSelected] = useState<number>();
  const [creating, setCreating] = useState(false);
  const [createProject, setCreateProject] = useState<number>();
  const state = useResource(useCallback((signal: AbortSignal) => canView ? settlementApi.acceptances({ search, project_id: projectId, status, stage, offset: (page - 1) * 20, limit: 20 }, signal) : Promise.resolve(null), [search, projectId, status, stage, page, canView]));
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); setSelected(undefined); setCreating(false); state.reload(); }
  const summary = state.data?.summary;
  const sum = (...keys: string[]) => summary ? keys.reduce((total, key) => total + (summary[key] ?? 0), 0) : undefined;
  if (selected !== undefined) return <AcceptanceDetailPage capabilities={capabilities} id={selected} onBack={() => { setSelected(undefined); state.reload(); }} onDenied={state.deny} />;
  return <CommercialWorkbench title="验收管理" description="发起阶段或最终验收，审核生效后生成开票事项。阶段验收不改变项目执行状态。"
    actions={<Space>{state.data?.items.some(row => (row.flow_revision ?? 1) >= 7 && row.can_approve) && <AcceptanceGroups onApproved={id => navigate(`/acceptance-groups/${id}`)} onDenied={state.deny} />}{canCreate && (!canView || state.data) && <Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => { setCreateProject(undefined); setCreating(true); }}>发起验收</Button>}</Space>}
    stats={[{ label: "待审核", value: sum("SUBMITTED", "INTERNAL_APPROVED", "PROCESSING") }, { label: "待修改", value: sum("DRAFT", "NEEDS_CHANGES", "WITHDRAWN") }, { label: "已通过", value: sum("ACCEPTED") }]}
    tabs={{ activeKey: stage, onChange: key => { setStage(key as typeof stage); setStatus(undefined); setPage(1); }, items: [{ key: "ALL", label: "全部" }, { key: "REVIEW", label: "待审核" }, { key: "CHANGES", label: "待修改" }, { key: "ACCEPTED", label: "已通过" }] }}
    toolbar={<><Input.Search placeholder="搜索验收编号、项目、客户、PM" allowClear onSearch={(v) => { setSearch(v.trim()); setPage(1); }} /><ProjectSelect value={projectId} onChange={(v) => { setProjectId(v); setPage(1); }} /><Select aria-label="验收状态" placeholder="全部状态" allowClear value={status} style={{ minWidth: 140 }} onChange={(value) => { setStatus(value); setStage("ALL"); setPage(1); }} options={Object.entries(labels).map(([value, label]) => ({ value, label }))} /></>}>
    {!canView ? <Alert type="info" title="可发起验收，但无权查看验收列表。" /> : !state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><AcceptanceTable capabilities={capabilities} items={state.data.items} navigate={navigate} onChanged={state.reload} onDenied={state.deny} onSelect={capabilities?.permissions_mode === "GRANULAR" ? undefined : setSelected} /><Pagination current={page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={setPage} /></>}
    <Modal width={720} title="选择验收项目" open={creating && (!canView || !!state.data)} onCancel={() => setCreating(false)} footer={null} destroyOnHidden><Space orientation="vertical" style={{ width: "100%" }}><ProjectSelect purpose="acceptance" value={createProject} onChange={setCreateProject} />{createProject && <CreateForSelectedProject capabilities={capabilities} key={createProject} projectId={createProject} onChanged={() => { setCreating(false); state.reload(); }} onDenied={state.deny} />}</Space></Modal>
  </CommercialWorkbench>;
}
import { clickableRow } from "@mmos/ui";
