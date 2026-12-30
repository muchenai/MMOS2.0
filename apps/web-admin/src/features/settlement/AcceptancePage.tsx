import { FilePreviewLink } from "../../shared/files/FilePreviewLink";
import { useCallback, useState } from "react";
import { Alert, App, Button, Descriptions, Modal, Pagination, Select, Space, Table, Tag } from "antd";
import { CommercialListPage, ProjectNameCell, clickableRow } from "@mmos/ui";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { usePilotFilters } from "../../shared/navigation/pilotNavigation";
import { useClampPage } from "../../shared/navigation/usePersistedState";
import { FileTextOutlined, PlusOutlined } from "@ant-design/icons";
import { useResource } from "../projects/useResource";
import { useProjectTableDrag } from "../projects/useProjectTableDrag";
import { ResourceState } from "../projects/ResourceState";
import { settlementApi, type Acceptance } from "./api";
import { AcceptanceV2Actions, AcceptanceV2Editor } from "./AcceptanceV2";
import { api, ApiError } from "../projects/api";
import { safeLink } from "../projects/fieldDefinitions";
import { AcceptanceHistory, AcceptanceSubmittedValues } from "./AcceptanceHistory";
import { AcceptanceBatchReview, type Reviewable } from "./AcceptanceBatchReview";
import type { TableProps } from "antd";
import { AcceptanceReview } from "./AcceptanceReview";
import { ProjectSelect } from "./ProjectSelect";
import type { Capabilities } from "../projects/api";
import { canUseObjectAction } from "../projects/permissions";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { enumOptions } from "../../shared/presentation/enumPresentation";
import { formatAmount } from "../../shared/presentation/formatAmount";
import { AcceptanceDetailPage } from "./AcceptanceDetailPage";
import { AcceptanceTaxCorrection } from "./AcceptanceTax";
import { handoffFailureMessage } from "./handoffMessage";
const materialLink = (value: string) => value && safeLink(value) ? <a href={value} target="_blank" rel="noreferrer">打开资料</a> : "—";
const acceptancePeriod = (start?: string | null, end?: string | null) => !start && !end ? "—" : `${start || "—"} 至 ${end || "—"}`;
const statusOptions = enumOptions("acceptance");
const invoiceLabels: Record<string, string> = { ADJUSTMENT_PENDING: "差额待处理", NOT_APPLICABLE: "未产生开票申请", PENDING: "待开票", COMPLETED: "已处理", UNINVOICED: "待开票", PARTIAL: "部分开票", INVOICED: "已开票", NO_INVOICE_REQUIRED: "无需开票", HIDDEN: "无权查看" };
const receiptLabels: Record<string, string> = { ADJUSTMENT_PENDING: "差额待处理", NOT_APPLICABLE: "暂无", UNPAID: "未回款", PARTIAL: "部分回款", PAID: "已回款", HIDDEN: "无权查看" };
const billingLabels: Record<string, string> = { PENDING: "待财务处理", COMPLETED: "已处理" };
export function AcceptanceTable({ rowSelection, items, capabilities, navigate, onChanged, onDenied, projectScoped = false, onSelect }: { rowSelection?: TableProps<Acceptance>["rowSelection"]; items: Acceptance[]; capabilities?: Capabilities; navigate: (path: string) => void; onChanged: () => void; onDenied: (error: Error) => void; projectScoped?: boolean; onSelect?: (id: number) => void }) {
  const [selectedId, setSelectedId] = useState<number>();
  const { message } = App.useApp();
  const approvalDenied = (error: Error) => {
    if (error instanceof ApiError && error.status === 403) void message.warning("审核权限已变更，请刷新后重新核对");
    onDenied(error);
  };
  const selected = items.find((row) => row.acceptance_id === selectedId);
  if (selectedId !== undefined && !selected) setSelectedId(undefined);
  return <><Table<Acceptance> rowSelection={rowSelection} sticky={!projectScoped} tableLayout="fixed" onRow={(row) => clickableRow(() => onSelect ? onSelect(row.acceptance_id) : setSelectedId(row.acceptance_id))} rowKey="acceptance_id" dataSource={items} pagination={false} scroll={{ x: projectScoped ? 1507 : 1747 }} columns={[
    ...(!projectScoped ? [{ title: "项目", fixed: "left" as const, width: 240, render: (_: unknown, row: Acceptance) => <ProjectNameCell name={row.project_name} subtitle={row.project_code} icon={<FileTextOutlined />} onClick={() => onSelect ? onSelect(row.acceptance_id) : navigate(`/projects/${row.project_id}`)} /> }] : []),
    { title: "验收编号 / 批次", width: 180, ellipsis: true, render: (_, row) => row.workflow_version === 2 ? `${row.acceptance_no || "提交后生成"} · 第 ${row.sequence} 批` : `第 ${row.sequence} 批 · 第 ${row.submission_number} 次提交` },
    { title: "名称", width: 150, ellipsis: true, dataIndex: "title" },
    { title: "类型", width: 88, render: (_, row) => row.is_final ? "最终验收" : "阶段验收" },
    { title: "周期", width: 190, render: (_, row) => row.workflow_version === 2 ? acceptancePeriod(row.period_start, row.period_end) : "历史流程" },
    { title: "验收数据量", width: 130, ellipsis: true, render: (_, row) => row.quantity_description || "—" },
    { title: "申报金额（元）", width: 140, dataIndex: "amount", align: "right", render: (value: string | null | undefined) => <span style={{ whiteSpace: "nowrap" }}>{formatAmount(value)}</span> }, { title: "验收状态", width: 115, render: (_, row) => <EnumTag domain="acceptance" value={row.status} label={row.workflow_version === 1 && row.status === "SUBMITTED" ? "待内部审核" : row.workflow_version === 1 && row.status === "ACCEPTED" ? "客户已确认" : undefined} /> },
    { title: "项目状态", width: 110, dataIndex: "project_status", render: (value: string) => <EnumTag domain="project" value={value} /> },
    { title: "开票结果", width: 144, render: (_, row) => <span style={{ whiteSpace: "nowrap" }}>{row.workflow_version === 2 ? invoiceLabels[row.invoice_status] ?? row.invoice_status ?? "—" : "历史流程"}</span> },
    { title: "操作", fixed: "right", width: 260, render: (_, row) => {
      const taskId = row.review_todo_id;
      return <Space wrap size={[12, 4]} className="acceptance-row-actions">
        <Space>
          <Button type="link" size="small" style={{ paddingInline: 0 }} onClick={() => onSelect ? onSelect(row.acceptance_id) : setSelectedId(row.acceptance_id)}>查看详情</Button>
          {row.workflow_version === 2 && row.status === "SUBMITTED" && taskId != null &&
            canUseObjectAction(capabilities, "annotation.approve_acceptance", row.can_approve) &&
            <AcceptanceReview key={`${row.version}:${taskId}`} batch={row} approveOnly
              submitReview={body => settlementApi.review(row.acceptance_id, { ...body, task_id: taskId })}
              onChanged={onChanged} onDenied={approvalDenied} />}
        </Space>
        {row.workflow_version === 2 ? <AcceptanceV2Actions variant="link" navigate={navigate} batch={row} onChanged={onChanged} onDenied={onDenied} /> : <Tag>历史V1验收（只读）</Tag>}
      </Space>;
    } },
  ]} />
    <Modal
      title={selected ? `第 ${selected.sequence} 批 · ${selected.title}` : "验收详情"}
      open={!!selected}
      onCancel={() => setSelectedId(undefined)}
      closable={{ "aria-label": "关闭" }}
      centered
      width={840}
      footer={null}
      destroyOnHidden
      styles={{ body: { maxHeight: "70dvh", overflowY: "auto", overflowWrap: "anywhere" } }}
    >
      {selected && <><Descriptions bordered size="small" column={{ xs: 1, sm: 2 }} items={[
        ...(selected.workflow_version === 2 ? [
          { key: "no", label: "验收编号", children: selected.acceptance_no || "提交后生成" },
          { key: "period", label: "验收周期", children: acceptancePeriod(selected.period_start, selected.period_end) },
          { key: "quantity", label: "数据量", children: selected.quantity_description || "—" },
          { key: "handoff", label: "财务交接", children: selected.billing_error_code ? handoffFailureMessage(selected.billing_error_code) : selected.billing_request_status ? billingLabels[selected.billing_request_status] ?? selected.billing_request_status : "尚未交接" },
          { key: "invoice", label: "开票状态", children: invoiceLabels[selected.invoice_status] ?? selected.invoice_status },
          { key: "receipt", label: "回款状态", children: receiptLabels[selected.receipt_status] ?? selected.receipt_status },
          { key: "screenshot", label: "验收截图", children: selected.evidence_file_id ? <FilePreviewLink fileId={selected.evidence_file_id} label="查看截图" /> : "—" },
          { key: "document", label: "验收文件", children: selected.acceptance_file_id ? <FilePreviewLink fileId={selected.acceptance_file_id} label="查看文件" /> : materialLink(selected.acceptance_url) },
          { key: "remarks", label: "备注", span: "filled" as const, children: selected.remarks || "—" },
        ] : [
          { key: "evidence", label: "客户确认凭证", children: materialLink(selected.evidence_url) },
          { key: "date", label: "客户确认日期", children: selected.confirmed_on || "—" },
        ]),
        { key: "taxBasis", label: "原单是否含税", children: selected.tax_basis === "INCLUSIVE" ? "含税" : selected.tax_basis === "EXCLUSIVE" ? "不含税" : "待确认" },
        { key: "taxAmount", label: "本批实际税额（元）", children: selected.tax_amount ?? (selected.tax_basis === "EXCLUSIVE" ? "未填写" : "待确认") },
        { key: "taxNet", label: "已确认不含税金额（元）", children: selected.net_amount ?? "原单金额（税额待确认）" },
        { key: "scope", label: "交付范围", span: "filled", children: selected.delivery_scope },
        { key: "material", label: "交付材料", children: materialLink(selected.material_url) },
        { key: "final", label: "最终批次", children: selected.is_final ? "是" : "否" },
      ]} />
        {selected.can_correct_tax && <div style={{ marginTop: 12 }}><AcceptanceTaxCorrection batch={selected} onChanged={onChanged} onDenied={onDenied} /></div>}
        {canUseObjectAction(capabilities, "annotation.view_acceptance_history", selected.can_view_history) && <section>
          <AcceptanceSubmittedValues values={selected.submitted_values} />
          <h3>操作记录</h3>
          <AcceptanceHistory revisions={selected.revisions} />
        </section>}
      </>}
    </Modal>
  </>;
}
function CreateForSelectedProject({ projectId, capabilities, onCancel, onReselect, onChanged, onDenied }: { projectId: number; capabilities?: Capabilities; onCancel: () => void; onReselect: () => void; onChanged: () => void; onDenied: (error: Error) => void }) {
  const granular = capabilities?.permissions_mode === "GRANULAR";
  const state = useResource(useCallback(async (signal: AbortSignal) => { const [project, summary] = await Promise.all([api.project(projectId, signal), granular ? Promise.resolve(null) : settlementApi.summary(projectId, signal)]); return { project, summary }; }, [projectId, granular]));
  if (state.error) {
    return <Modal open title="无法发起验收" onCancel={onCancel} destroyOnHidden footer={<Space><Button onClick={onCancel}>关闭</Button><Button type="primary" onClick={onReselect}>重新选择项目</Button></Space>}>
      <ResourceState error={state.error} reload={state.reload} />
    </Modal>;
  }
  if (!state.data) return <ResourceState reload={state.reload} />;
  const delegated = state.data.project.member_actions?.includes("acceptance") === true;
  const canCreate = granular
    ? (delegated || capabilities?.operations?.["annotation.create_acceptance"]) && state.data.project.can_create_acceptance
    : state.data.summary?.can_create_acceptance;
  if (!canCreate) {
    return <Modal open title="无法发起验收" onCancel={onCancel} destroyOnHidden footer={<Space><Button onClick={onCancel}>关闭</Button><Button type="primary" onClick={onReselect}>重新选择项目</Button></Space>}>
      <Alert type="warning" showIcon title="该项目当前不可发起验收，请重新选择项目。" />
    </Modal>;
  }
  return <AcceptanceV2Editor autoOpen onCancel={onCancel} canViewSummary={canUseObjectAction(capabilities, "annotation.view_settlement_summary", state.data.project.can_view_settlement_summary === true)} canSubmit={!granular || delegated || capabilities?.operations?.["annotation.submit_acceptance"] === true} projectId={projectId} projectSource={state.data.project} acceptanceSource={state.data.summary?.acceptance_source} onChanged={onChanged} onDenied={onDenied} />;
}
function AcceptanceReviewList({ capabilities, navigate, canCreate, canView = true }: { capabilities?: Capabilities; canView?: boolean; navigate: (path: string) => void; canCreate: boolean }) {
  const [filters, setFilters] = usePilotFilters("acceptances");
  const dragHandlers = useProjectTableDrag();
  const { page, search, status, stage, pageSize = 20 } = filters;
  const [selected, setSelected] = useState<number>();
  const [checked, setChecked] = useState<Acceptance[]>([]);
  const [reviewing, setReviewing] = useState<Reviewable[]>();
  const [creating, setCreating] = useState(false);
  const [createProject, setCreateProject] = useState<number>();
  const state = useResource(useCallback((signal: AbortSignal) => canView ? settlementApi.acceptances({ search, status, stage, offset: (page - 1) * pageSize, limit: pageSize }, signal) : Promise.resolve(null), [search, status, stage, page, pageSize, canView]), { refreshOnPermissionsChanged: true });
  const eligible = (row: Acceptance): row is Reviewable =>
    row.workflow_version === 2 && row.flow_revision >= 7 && row.status === "SUBMITTED" &&
    row.review_todo_id != null && canUseObjectAction(capabilities, "annotation.approve_acceptance", row.can_approve);
  const rows = state.data?.items ?? [];
  const chosen = rows.filter(eligible).filter(row => checked.includes(row));
  const showBatch = rows.some(eligible);
  if (reviewing && !reviewing.every(row => rows.includes(row) && eligible(row))) setReviewing(undefined);
  const clampPage = useCallback((nextPage: number) => setFilters(previous => ({ ...previous, page: nextPage })), [setFilters]);
  useClampPage(state.data?.count, page, pageSize, clampPage, canView);
  const hasFilters = Boolean(search) || Boolean(status) || stage !== "ALL";
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); setSelected(undefined); setCreating(false); state.reload(); }
  if ((state.error && (selected !== undefined || creating)) || (!canView && selected !== undefined)) { setSelected(undefined); setCreating(false); setCreateProject(undefined); }
  if (selected !== undefined) return <AcceptanceDetailPage navigate={navigate} capabilities={capabilities} id={selected} onBack={() => { setSelected(undefined); state.reload(); }} onDenied={state.deny} />;
  return <CommercialListPage label="验收管理"
    tabs={{ className: "acceptance-status-tabs", activeKey: stage, onChange: key => { setFilters(previous => ({ ...previous, stage: key as typeof stage, status: undefined, page: 1 })); }, items: [{ key: "ALL", label: "全部" }, { key: "REVIEW", label: "待审核" }, { key: "CHANGES", label: "待修改" }, { key: "ACCEPTED", label: "已通过" }] }}
    toolbar={<>
      <ControlledSearchInput aria-label="搜索验收" placeholder="搜索验收编号、项目、客户、PM" value={search}
        onSearch={value => setFilters(previous => ({ ...previous, search: value, page: 1 }))} />
      <Select aria-label="验收状态" placeholder="全部状态" allowClear value={status} style={{ minWidth: 140 }}
        onChange={value => setFilters(previous => ({ ...previous, status: value, stage: "ALL", page: 1 }))}
        options={statusOptions} />
      {hasFilters && <Button onClick={() => setFilters({ search: "", status: undefined, stage: "ALL", page: 1 })}>清除条件</Button>}
      {showBatch && <Button disabled={!chosen.length} onClick={() => setReviewing(chosen)}>批量通过</Button>}
      {canCreate && !state.error && (!canView || state.data) && <Button className="commercial-toolbar-action" type="primary" icon={<PlusOutlined aria-hidden />}
        onClick={() => { setCreateProject(undefined); setCreating(true); }}>发起验收</Button>}
    </>}>
    {state.error ? <ResourceState error={state.error} reload={state.reload} /> : !canView ? <Alert type="info" title="可发起验收，但无权查看验收列表。" /> : !state.data ? <ResourceState error={state.error} reload={state.reload} /> : <>
      <div className="acceptance-list-table" {...dragHandlers}>
        <AcceptanceTable rowSelection={showBatch ? {
          fixed: true,
          selectedRowKeys: chosen.map(row => row.acceptance_id),
          onChange: (_, selectedRows) => setChecked(selectedRows),
          getCheckboxProps: row => ({ disabled: !eligible(row), "aria-label": `选择${row.project_name}第${row.sequence}批` }),
        } : undefined} capabilities={capabilities} items={state.data.items} navigate={navigate} onChanged={state.reload} onDenied={state.deny} onSelect={capabilities?.permissions_mode === "GRANULAR" ? undefined : setSelected} />
      </div>
      <Pagination current={page} pageSize={pageSize} total={state.data.count} pageSizeOptions={[20, 50, 100]}
        showSizeChanger={state.data.count > 20 || pageSize !== 20} onChange={(value, size) => {
          setFilters(previous => ({ ...previous, pageSize: size, page: size === pageSize ? value : 1 }));
        }} />
    </>}
    {reviewing && <AcceptanceBatchReview rows={reviewing} onDenied={state.deny}
      onCancel={() => setReviewing(undefined)} onChanged={() => {
        setReviewing(undefined);
        setChecked([]);
        state.reload();
      }} />}
    {!state.error && creating && createProject === undefined && <Modal width={720} title="选择验收项目" open={!canView || !!state.data} onCancel={() => setCreating(false)} footer={null} destroyOnHidden><ProjectSelect purpose="acceptance" value={createProject} onChange={setCreateProject} /></Modal>}
    {!state.error && creating && createProject !== undefined && <CreateForSelectedProject capabilities={capabilities} key={createProject} projectId={createProject} onReselect={() => setCreateProject(undefined)} onCancel={() => { setCreating(false); setCreateProject(undefined); }} onChanged={() => { setCreating(false); setCreateProject(undefined); state.reload(); }} onDenied={state.deny} />}

  </CommercialListPage>;
}

export function AcceptancePage(props: { capabilities?: Capabilities; canView?: boolean; navigate: (path: string) => void; canCreate: boolean }) {
  return <AcceptanceReviewList {...props} />;
}
