import { useCallback, useRef, useState, type ReactNode } from "react";
import { Alert, Button, Descriptions, Form, Input, Modal, Pagination, Select, Space, Table, Tabs, Tag, Timeline, Tooltip, Typography } from "antd";
import { DateInput, EntityListPage, FilterPanel, ObjectDetailPage, useStickyStack } from "@mmos/ui";
import { erpApi } from "../../shared/api/client";
import { ControlledFileUpload } from "../../shared/components/ControlledFileUpload";
import { FilePreviewLink } from "../../shared/files/FilePreviewLink";
import { canEditField, canReadField, canSearchInvoiceFields, editablePayload, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { financePageFromParams, financeReturnTo, withFinanceReturnTo } from "../../shared/navigation/financeNavigation";
import { useClampPage, useUrlSyncedPersistedState } from "../../shared/navigation/usePersistedState";
import { result } from "../projects/api";
import { companyLabel } from "../projects/customerContactDefinitions";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { billingApplicationApi, type BillingApplication, type BillingApplicationStatus, type BillingCandidate } from "./billingApplicationApi";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { refreshTodos } from "../todos/api";
import { moneyTotal, newRequestKey } from "./validation";
import { formatCashDisplay } from "../operations/cashDisplay";
import "./billingApplicationDetail.css";

const labels: Record<BillingApplicationStatus, string> = { SUBMITTED: "待财务开票", RETURNED: "已驳回", CANCELLED: "已取消", INVOICED: "已开票", COMPLETED_ZERO: "无需开票" };
const statusColors: Record<BillingApplicationStatus, string> = { SUBMITTED: "processing", RETURNED: "error", CANCELLED: "default", INVOICED: "success", COMPLETED_ZERO: "default" };
const historyLabels: Record<string, string> = { SUBMITTED: "提交申请", RETURNED: "驳回申请", CANCELLED: "取消申请", COMPLETED_ZERO: "确认无需开票", INVOICED: "登记真实发票", COMPANY_CONFIRMED: "确认主体" };
const closedReasonLabels: Partial<Record<BillingApplicationStatus, string>> = { RETURNED: "驳回原因", CANCELLED: "取消原因", COMPLETED_ZERO: "无需开票原因" };
/** Projected finance fields are null when unreadable; the detail page leaves those out instead of printing a placeholder. */
const hasText = (value: unknown): value is string => typeof value === "string" && value.trim() !== "";
const go = (navigate: ((path: string) => void) | undefined, path: string) => navigate ? navigate(path) : window.location.assign(path);
const textValue = (value: unknown) => value == null ? "无权查看" : value === "" ? "—" : String(value);
const billingAmount = (value: unknown) => formatCashDisplay(textValue(value));

function applicationCompanyLabel(application: BillingApplication) {
  const amount = application.total_amount;
  if (application.status === "COMPLETED_ZERO" || (amount != null && String(amount).trim() !== "" && Number(amount) === 0)) return "无需绑定";
  return application.company_confirmed || application.invoice_id ? companyLabel(application.company_snapshot) : "待确认";
}

/** PMO entry for turning approved acceptances into billing applications. */
export const billingArrangementPath = "/billing-applications";
const arrangementTabs = ["candidates", "applications"] as const;
type ArrangementTab = typeof arrangementTabs[number];
const arrangementTabLayer = [":scope > .ant-tabs > .ant-tabs-nav"];
const ARRANGEMENT_TAB_PARAMS = ["billing_tab"] as const;
const CANDIDATE_PARAMS = ["candidate_search", "candidate_page"] as const;
const APPLICATION_PARAMS = ["application_search", "application_status", "application_page"] as const;

type CandidateListState = { search: string; page: number };
type ApplicationListState = { search: string; status: BillingApplicationStatus | undefined; page: number };

const defaultCandidateState: CandidateListState = { search: "", page: 1 };

function normalizeCandidateState(raw: unknown, fallback: CandidateListState): CandidateListState {
  if (!raw || typeof raw !== "object") return fallback;
  const obj = raw as Record<string, unknown>;
  return {
    search: typeof obj.search === "string" ? obj.search : fallback.search,
    page: typeof obj.page === "number" && Number.isInteger(obj.page) && obj.page >= 1 ? obj.page : fallback.page,
  };
}

function normalizeApplicationState(raw: unknown, fallback: ApplicationListState): ApplicationListState {
  if (!raw || typeof raw !== "object") return fallback;
  const obj = raw as Record<string, unknown>;
  const status =
    obj.status === undefined
      ? undefined
      : typeof obj.status === "string" && Object.hasOwn(labels, obj.status)
        ? (obj.status as BillingApplicationStatus)
        : fallback.status;
  return {
    search: typeof obj.search === "string" ? obj.search : fallback.search,
    status,
    page: typeof obj.page === "number" && Number.isInteger(obj.page) && obj.page >= 1 ? obj.page : fallback.page,
  };
}

export function BillingArrangementPage({ navigate }: { navigate: (path: string) => void }) {
  const [active, setActive] = useUrlSyncedPersistedState<ArrangementTab>({
    slotKey: "finance.billingArrangement.tab",
    defaultValue: "candidates",
    ownedParams: ARRANGEMENT_TAB_PARAMS,
    readFromUrl: (params, fallback) => arrangementTabs.find(tab => tab === params.get("billing_tab")) ?? fallback,
    writeToUrl: (value, params) => {
      if (value !== "candidates") params.set("billing_tab", value);
    },
    normalize: (raw, fallback) =>
      typeof raw === "string" && arrangementTabs.includes(raw as ArrangementTab) ? (raw as ArrangementTab) : fallback,
  });
  const root = useRef<HTMLDivElement>(null);
  useStickyStack(root, arrangementTabLayer);
  return <div ref={root} className="erp-sticky-list"><Tabs className="erp-control-tabs" activeKey={active} onChange={key => { setActive(arrangementTabs.find(item => item === key) ?? "candidates"); }} destroyOnHidden items={[
    { key: "candidates", label: "待安排开票", children: <BillingCandidates allowed navigate={navigate} /> },
    { key: "applications", label: "已提交申请", children: <BillingApplications navigate={navigate} /> },
  ]} /></div>;
}

export function BillingCandidates({ allowed, navigate }: { allowed: boolean; navigate: (path: string) => void }) {
  if (!allowed) return <Alert type="warning" title="无权管理 PMO 开票申请" />;
  return <CandidateList navigate={navigate} />;
}
function CandidateList({ navigate }: { navigate: (path: string) => void }) {
  const [query, setQuery, resetQuery] = useUrlSyncedPersistedState<CandidateListState>({
    slotKey: "finance.billingArrangement.candidates",
    defaultValue: defaultCandidateState,
    ownedParams: CANDIDATE_PARAMS,
    readFromUrl: params => ({
      search: (params.get("candidate_search") ?? "").trim(),
      page: financePageFromParams(params, "candidate_page"),
    }),
    writeToUrl: (value, params) => {
      if (value.search) params.set("candidate_search", value.search);
      if (value.page > 1) params.set("candidate_page", String(value.page));
    },
    normalize: normalizeCandidateState,
  });
  const { page, search } = query;
  const [selected, setSelected] = useState<BillingCandidate[]>([]);
  const [reason, setReason] = useState<string | null>(null);
  const attempt = useRef({ content: "", key: "" });
  const state = useResource(useCallback((signal: AbortSignal) => billingApplicationApi.candidates({ search, offset: (page - 1) * 20, limit: 20 }, signal), [page, search]), { refreshOnPermissionsChanged: true });
  const clampPage = useCallback((nextPage: number) => setQuery(prev => ({ ...prev, page: nextPage })), [setQuery]);
  useClampPage(state.data?.count, page, 20, clampPage);
  const mutation = useMutation(error => { setReason(null); setSelected([]); state.deny(error); });
  const closePreview = () => { mutation.reset(); setReason(null); };
  const select = (rows: BillingCandidate[]) => { closePreview(); setSelected(rows); };
  const incompatible = selected.some(row => row.customer_id !== selected[0].customer_id);
  const submit = () => {
    if (reason === null || !state.data || !selected.length || incompatible || mutation.pending) return;
    const body = { items: selected.map(row => ({ acceptance_id: row.acceptance_id, version: row.version })), reason: reason.trim() };
    const content = JSON.stringify(body);
    if (attempt.current.content !== content) attempt.current = { content, key: newRequestKey() };
    void mutation.run(() => billingApplicationApi.create({ ...body, idempotency_key: attempt.current.key }), application => { refreshTodos(); navigate(withFinanceReturnTo(`/billing-applications/${application.id}`)); });
  };
  return <EntityListPage title="待安排开票" showHeader={false} className="billing-candidates-list">
    <FilterPanel>
      <ControlledSearchInput aria-label="搜索待安排开票" placeholder="搜索项目或验收编号" allowClear value={search} onSearch={value => { setQuery({ search: value, page: 1 }); select([]); }} />
      {Boolean(search) && <Button onClick={() => { resetQuery(); select([]); }}>清除条件</Button>}
      <Button type="primary" disabled={!state.data || !selected.length || incompatible} onClick={() => { mutation.reset(); setReason(""); }}>预览开票申请</Button>
    </FilterPanel>
    {incompatible && <Alert type="warning" showIcon title="只能合并同一客户的验收批次" />}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <>
      <Typography.Paragraph>符合条件 {state.data.count} 个批次 · 已选择 {selected.length} 个</Typography.Paragraph>
      <Table<BillingCandidate>
        className="billing-candidates-table"
        sticky
        size="small"
        tableLayout="fixed"
        rowKey="acceptance_id"
        dataSource={state.data.items}
        pagination={false}
        rowSelection={{ columnWidth: 32, selectedRowKeys: selected.map(row => row.acceptance_id), preserveSelectedRowKeys: true, onChange: (_, rows) => select(rows) }}
        columns={[
          { title: "项目", dataIndex: "project_name", width: "25%" },
          { title: "验收编号", dataIndex: "acceptance_no", width: "16%", render: (_, row) => row.acceptance_no || `历史批次 #${row.acceptance_id}` },
          { title: "客户", dataIndex: "customer_name", width: "17%" },
          { title: "来源主体", width: "20%", render: (_, row) => companyLabel(row.company_snapshot) },
          { title: "本次开票金额（元）", dataIndex: "target_amount", align: "right", render: billingAmount },
        ]}
      />
      <Pagination current={page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={value => setQuery(prev => ({ ...prev, page: value }))} />
    </>}
    <Modal title="确认 PMO 开票申请" open={reason !== null && !!state.data} onCancel={() => !mutation.pending && closePreview()} onOk={submit} okText="确认提交申请" cancelText="取消" cancelButtonProps={{ disabled: mutation.pending }} confirmLoading={mutation.pending} width={800}>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Descriptions column={1} items={[{ key: "customer", label: "客户", children: selected[0]?.customer_name }]} />
      <Typography.Paragraph>合计 {formatCashDisplay(moneyTotal(selected.map(row => String(row.target_amount))))} 元 · {selected.length} 个验收批次</Typography.Paragraph>
      <Table<BillingCandidate> rowKey="acceptance_id" dataSource={selected} pagination={false} columns={[{ title: "项目", dataIndex: "project_name" }, { title: "验收编号", dataIndex: "acceptance_no", render: (_, row) => row.acceptance_no || `历史批次 #${row.acceptance_id}` }, { title: "金额（元）", dataIndex: "target_amount", align: "right", render: billingAmount }]} />
      <Input.TextArea aria-label="申请说明" placeholder="申请说明（选填）" value={reason ?? ""} disabled={mutation.pending} onChange={event => setReason(event.target.value)} maxLength={1000} />
    </Modal>
  </EntityListPage>;
}

export function BillingApplications({ finance = false, navigate, access }: { finance?: boolean; navigate?: (path: string) => void; access?: FieldAccessMap }) {
  const canFilterStatus = !finance || access?.status?.read === "full";
  const canSearch = !finance || canSearchInvoiceFields(access);
  const defaultStatus: BillingApplicationStatus | undefined = finance ? "SUBMITTED" : undefined;
  const [query, setQuery, resetQuery] = useUrlSyncedPersistedState<ApplicationListState>({
    slotKey: finance ? "finance.billingApplications.finance" : "finance.billingArrangement.applications",
    defaultValue: { search: "", status: defaultStatus, page: 1 },
    ownedParams: APPLICATION_PARAMS,
    readFromUrl: (params, fallback) => {
      const value = params.get("application_status");
      const status =
        value === "ALL"
          ? undefined
          : value && Object.hasOwn(labels, value)
            ? (value as BillingApplicationStatus)
            : fallback.status;
      return {
        search: (params.get("application_search") ?? "").trim(),
        status,
        page: financePageFromParams(params, "application_page"),
      };
    },
    writeToUrl: (value, params) => {
      if (value.search) params.set("application_search", value.search);
      if (value.status !== undefined) {
        if (!finance || value.status !== "SUBMITTED") params.set("application_status", value.status);
      } else if (finance) {
        params.set("application_status", "ALL");
      }
      if (value.page > 1) params.set("application_page", String(value.page));
    },
    normalize: normalizeApplicationState,
  });
  const { page, search, status } = query;
  const state = useResource(useCallback((signal: AbortSignal) => billingApplicationApi.list(finance, { status: canFilterStatus ? status : undefined, search: canSearch ? search : undefined, offset: (page - 1) * 20, limit: 20 }, signal), [finance, status, search, page, canFilterStatus, canSearch]), { refreshOnPermissionsChanged: true });
  const clampPage = useCallback((nextPage: number) => setQuery(prev => ({ ...prev, page: nextPage })), [setQuery]);
  useClampPage(state.data?.count, page, 20, clampPage);
  const hasFilters = (canSearch && Boolean(search)) || (canFilterStatus && status !== defaultStatus);
  return <EntityListPage title={finance ? canFilterStatus && status === "SUBMITTED" ? "待开票申请" : "开票申请" : "已提交申请"} showHeader={finance} className={finance ? undefined : "erp-split-list"} filters={<FilterPanel>
    {canSearch && <ControlledSearchInput aria-label="搜索开票申请" placeholder="搜索客户、项目、验收编号" allowClear value={search} onSearch={value => setQuery(prev => ({ ...prev, search: value, page: 1 }))} />}
    {canFilterStatus && <Select<BillingApplicationStatus> aria-label="开票申请状态" allowClear placeholder="全部状态" value={status} style={{ width: 170 }} options={Object.entries(labels).map(([value, label]) => ({ value, label }))} onChange={value => setQuery(prev => ({ ...prev, status: value, page: 1 }))} />}
    {hasFilters && <Button onClick={resetQuery}>清除条件</Button>}
    {finance && <Button onClick={state.reload}>刷新</Button>}
  </FilterPanel>}>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><Typography.Paragraph>当前条件共 {state.data.count} 份申请</Typography.Paragraph><Table<BillingApplication> sticky={!finance} rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 1000 }} columns={[
      { title: "申请编号", render: (_, row) => `#${row.id}` }, { title: "客户", dataIndex: "customer_name", render: textValue }, { title: "公司主体", render: (_, row) => applicationCompanyLabel(row) }, { title: "验收批次", render: (_, row) => row.members.length }, { title: "金额（元）", dataIndex: "total_amount", align: "right", render: billingAmount }, { title: "状态", render: (_, row) => <Space><Tag>{row.status ? labels[row.status] : "无权查看"}</Tag>{row.needs_reconfirmation && <Tag color="warning">需要重新安排</Tag>}</Space> },
      { title: "操作", render: (_, row) => <Button type="link" onClick={() => go(navigate, withFinanceReturnTo(`${finance ? "/finance" : ""}/billing-applications/${row.id}`))}>查看申请</Button> },
    ]} /><Pagination current={page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={value => setQuery(prev => ({ ...prev, page: value }))} /></>}
  </EntityListPage>;
}

export function BillingApplicationDetail({ id, projectId, finance = false, canManage = false, navigate }: { id: number; projectId?: number; finance?: boolean; canManage?: boolean; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => billingApplicationApi.detail(id, finance, signal, projectId), [id, finance, projectId]), { refreshOnPermissionsChanged: true });
  const [closing, setClosing] = useState(false);
  const [zero, setZero] = useState(false);
  const [changingCompany, setChangingCompany] = useState(false);
  const [form] = Form.useForm<{ reason: string }>();
  const attempt = useRef({ content: "", key: "" });
  const mutation = useMutation(error => { setClosing(false); state.deny(error); });
  const projectBack = projectId !== undefined ? `/projects/${projectId}/finance?finance_tab=requests` : undefined;
  const back = financeReturnTo(projectBack ?? (finance ? "/invoices?invoice_tab=matters" : `${billingArrangementPath}?billing_tab=applications`), projectBack ? [projectBack] : ["/todos", "/invoices", "/acceptances", billingArrangementPath]);
  const backAction = { label: projectId !== undefined ? "返回项目财务" : "返回列表", onClick: () => navigate(back) };
  if (!state.data) return state.error
    ? <ObjectDetailPage title={`开票申请 #${id}`} back={backAction}><ResourceState error={state.error} reload={state.reload} /></ObjectDetailPage>
    : <ResourceState reload={state.reload} />;
  const application = state.data;
  const changed = () => { setChangingCompany(false); refreshTodos(); state.reload(); };
  const openClosing = (zeroAmount: boolean) => { mutation.reset(); setZero(zeroAmount); form.resetFields(); setClosing(true); };
  const companyPending = applicationCompanyLabel(application) === "待确认";
  const canEditCompany = finance && canManage && application.can_confirm_company;
  const actions = [
    canManage && (finance ? application.can_return : application.can_cancel) && <Button key="close" danger={finance} onClick={() => openClosing(false)}>{finance ? "驳回申请" : "取消申请"}</Button>,
    finance && canManage && !application.needs_reconfirmation && application.can_complete_zero && <Button key="zero" onClick={() => openClosing(true)}>无需开票</Button>,
    finance && application.invoice_id && <Button key="invoice" onClick={() => navigate(withFinanceReturnTo(projectId !== undefined ? `/projects/${projectId}/finance/invoices/${application.invoice_id}` : `/invoices/${application.invoice_id}`, back))}>查看真实发票</Button>,
    finance && canManage && !application.needs_reconfirmation && (application.can_create_invoice || (!application.company_confirmed && application.can_confirm_company && !application.can_complete_zero)) && <ApplicationInvoiceEditor key={`register:${id}:${application.version}`} application={application} onChanged={changed} onDenied={state.deny} />,
  ].filter(Boolean);
  const status = <Space size={6} wrap>{application.status ? <Tag color={statusColors[application.status]}>{labels[application.status]}</Tag> : <Tag>无权查看</Tag>}{application.needs_reconfirmation && <Tag color="warning">需要重新安排</Tag>}</Space>;
  const close = ({ reason }: { reason: string }) => {
    const body = { version: application.version, reason: reason.trim() };
    const content = JSON.stringify(body);
    if (attempt.current.content !== content) attempt.current = { content, key: newRequestKey() };
    void mutation.run(() => (zero ? billingApplicationApi.completeZero(id, { ...body, idempotency_key: attempt.current.key }) : billingApplicationApi.close(id, finance, { ...body, idempotency_key: attempt.current.key })), () => { setClosing(false); refreshTodos(); state.reload(); });
  };
  return <ObjectDetailPage title={`开票申请 #${id}`} back={backAction} status={status} actions={actions.length ? actions : undefined}>
    <div className="billing-detail">
      {application.needs_reconfirmation && <Alert type="warning" showIcon title="申请内容已变更，需要重新安排开票" description={application.reconfirmation_reason || (finance ? "请驳回申请，由 PMO 重新安排验收批次和金额。" : "请取消当前申请后，重新选择验收批次并提交申请。")} />}
      {canEditCompany && (companyPending || changingCompany) && <ApplicationCompanyGuide key={`company:${id}:${application.version}`} application={application} replacing={!companyPending} onCancel={() => setChangingCompany(false)} onChanged={changed} onDenied={state.deny} />}
      <ApplicationInfoCard application={application} companyPending={companyPending} pendingShownByGuide={canEditCompany} onChangeCompany={canEditCompany && !companyPending && !changingCompany ? () => setChangingCompany(true) : undefined} />
      <ApplicationMembersCard application={application} finance={finance} projectId={projectId} />
      <ApplicationHistoryCard history={application.application_history} />
    </div>
    <Modal title={zero ? "确认无需开票" : finance ? "驳回申请" : "取消申请"} open={closing} onCancel={() => { if (!mutation.pending) { mutation.reset(); setClosing(false); } }} onOk={() => form.submit()} okText={zero ? "确认无需开票" : finance ? "确认驳回" : "确认取消"} okButtonProps={{ danger: finance && !zero }} confirmLoading={mutation.pending}>
      {finance && !zero && <Alert type="info" showIcon title="驳回后由 PMO 重新安排开票。" />}
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Form form={form} layout="vertical" onFinish={close}><Form.Item name="reason" label={zero ? "处理原因" : finance ? "驳回原因" : "取消原因"} rules={[{ required: true, whitespace: true, message: "请填写原因" }]}><Input.TextArea maxLength={1000} /></Form.Item></Form>
    </Modal>
  </ObjectDetailPage>;
}

const buyerFactFields = [["full_name", "购买方名称"], ["taxpayer_id", "购买方税号"], ["invoice_project_name", "开票项目"], ["tax_classification_code", "税收编码"], ["payment_terms_days", "账期天数"]] as const;
/** Buyer facts for the 3-column header grid; unreadable (null) fields are omitted and the tax id can be copied. */
function companyFactItems(company: Record<string, unknown>) {
  return buyerFactFields.filter(([key]) => company[key] != null).map(([key, label]) => {
    const text = company[key] === "" ? "—" : String(company[key]);
    return { key, label, children: key === "taxpayer_id" && text !== "—" ? <Typography.Text copyable={{ text, tooltips: ["复制税号", "已复制"] }}>{text}</Typography.Text> : text };
  });
}

/** Equal 3-column grid (2 on tablets, 1 on phones) so long values never push the other columns aside. */
function FactGrid({ items }: { items: { key: string; label: string; children: ReactNode }[] }) {
  return <dl className="billing-detail-facts">{items.map(item => <div key={item.key} className="billing-detail-fact"><dt>{item.label}</dt><dd>{item.children}</dd></div>)}</dl>;
}

function ApplicationInfoCard({ application, companyPending, pendingShownByGuide, onChangeCompany }: { application: BillingApplication; companyPending: boolean; pendingShownByGuide: boolean; onChangeCompany?: () => void }) {
  const company = applicationCompanyLabel(application);
  // Viewers who cannot confirm never see the guide, so the pending state stays visible in the facts grid for them.
  const companyItem = companyPending
    ? pendingShownByGuide ? [] : [{ key: "company", label: "公司主体", children: <Tag color="gold">待确认</Tag> }]
    : [{ key: "company", label: "公司主体", children: <Space size={4} wrap><span>{company}</span>{onChangeCompany && <Button type="link" size="small" className="billing-detail-inline-action" onClick={onChangeCompany}>更换主体</Button>}</Space> }];
  const items = [
    ...(application.company_confirmed || application.invoice_id ? companyFactItems({ ...application, full_name: application.customer_full_name }) : []),
    ...companyItem,
    ...(application.company_confirmed_by_name ? [{ key: "actor", label: "确认人", children: application.company_confirmed_by_name }] : []),
    ...(application.company_confirmed_at ? [{ key: "time", label: "确认时间", children: formatDateTime(application.company_confirmed_at) }] : []),
  ];
  const closedLabel = (application.status && closedReasonLabels[application.status]) || "处理说明";
  return <section className="billing-detail-card" aria-label="开票信息">
    <div className="billing-detail-summary">
      <div className="billing-detail-summary-main">
        {hasText(application.customer_name) && <div className="billing-detail-customer">{application.customer_name}</div>}
        {hasText(application.reason) && <div className="billing-detail-note">{application.reason}</div>}
      </div>
      {application.total_amount != null && <div className="billing-detail-amount" aria-label="开票总金额"><span className="billing-detail-amount-label">开票总金额</span><strong><span className="billing-detail-currency">¥</span><span>{formatCashDisplay(String(application.total_amount))}</span></strong></div>}
    </div>
    {hasText(application.closed_reason) && <Alert className="billing-detail-closed" type={application.status === "RETURNED" ? "error" : "warning"} showIcon title={closedLabel} description={application.closed_reason} />}
    {items.length > 0 ? <FactGrid items={items} /> : companyPending && <Typography.Paragraph type="secondary" className="billing-detail-empty">确认开票主体后显示购买方抬头信息。</Typography.Paragraph>}
  </section>;
}

function ApplicationMembersCard({ application, finance, projectId }: { application: BillingApplication; finance: boolean; projectId?: number }) {
  const rows = application.members.map((member, index) => ({ ...member, key: String(index) }));
  return <section className="billing-detail-card" aria-labelledby="billing-detail-members">
    <div className="billing-detail-card-header"><Typography.Title level={2} id="billing-detail-members" className="billing-detail-card-title">开票明细</Typography.Title><span className="billing-detail-card-extra">共 {rows.length} 项</span></div>
    <Table rowKey="key" className="billing-detail-members" dataSource={rows} pagination={false} scroll={{ x: 820 }} columns={[
      { title: "项目", dataIndex: "project_name", render: textValue },
      { title: "来源主体", render: (_, row) => companyLabel(row.company_snapshot) },
      { title: "验收编号", dataIndex: "acceptance_no", render: (_, row) => finance && projectId === undefined && !canReadField(row.field_access, "acceptance_no") ? "无权查看" : row.acceptance_no || `历史批次 #${row.acceptance_id ?? row.batch_id}` },
      { title: "金额（元）", dataIndex: "target_amount", align: "right", className: "billing-detail-money", render: billingAmount },
      { title: "验收资料", render: (_, row) => <Space size={12} wrap>{row.evidence_file_id && <FilePreviewLink fileId={row.evidence_file_id} label="验收截图" />}{row.acceptance_file_id && <FilePreviewLink fileId={row.acceptance_file_id} label="验收文件" />}{!row.evidence_file_id && !row.acceptance_file_id && <Typography.Text type="secondary">—</Typography.Text>}</Space> },
    ]} />
  </section>;
}

function ApplicationHistoryCard({ history }: { history: BillingApplication["application_history"] }) {
  const items = [...(history ?? [])].sort((left, right) => Date.parse(right.created_at) - Date.parse(left.created_at) || right.id - left.id);
  return <section className="billing-detail-card" aria-labelledby="billing-detail-history">
    <div className="billing-detail-card-header"><Typography.Title level={2} id="billing-detail-history" className="billing-detail-card-title">申请记录</Typography.Title></div>
    {items.length ? <Timeline className="billing-detail-timeline" items={items.map(item => ({
      key: item.id,
      color: item.action === "RETURNED" || item.action === "CANCELLED" ? "red" : item.action === "INVOICED" || item.action === "COMPLETED_ZERO" ? "green" : "blue",
      content: <div className="billing-detail-event">
        <div className="billing-detail-event-head"><strong>{historyLabels[item.action ?? ""] ?? textValue(item.action)}</strong><time dateTime={item.created_at}>{formatDateTime(item.created_at)}</time></div>
        {hasText(item.reason) && <div className="billing-detail-event-note">{item.reason}</div>}
      </div>,
    }))} /> : <Typography.Text type="secondary">暂无记录</Typography.Text>}
  </section>;
}

/** Light-blue guide under the header: shown while the company is pending, or after 更换主体 on a confirmed one. */
function ApplicationCompanyGuide({ application, replacing, onCancel, onChanged, onDenied }: { application: BillingApplication; replacing: boolean; onCancel: () => void; onChanged: () => void; onDenied: (error: Error) => void }) {
  const [companyId, setCompanyId] = useState<number | undefined>(application.company_id ?? undefined);
  const [search, setSearch] = useState("");
  const state = useResource(useCallback((signal: AbortSignal) => billingApplicationApi.companies(application.id, { search, offset: 0, limit: 50 }, signal), [application.id, search]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(error => { state.deny(error); onDenied(error); });
  const attempt = useRef({ content: "", key: "" });
  const selected = state.data?.items.find(company => company.company_id === companyId);
  const previewChanged = selected && (!application.company_confirmed || selected.company_id !== application.company_id || [
    [selected.full_name, application.customer_full_name], [selected.taxpayer_id, application.taxpayer_id],
    [selected.invoice_project_name, application.invoice_project_name], [selected.tax_classification_code, application.tax_classification_code],
    [selected.payment_terms_days, application.payment_terms_days],
  ].some(([current, confirmed]) => (current ?? null) !== (confirmed ?? null)));
  const options = (state.data?.items ?? []).filter(company => company.status === "ACTIVE").map(company => ({ value: company.company_id, label: companyLabel(company), disabled: false }));
  if (companyId != null && companyId === application.company_id && !options.some(option => option.value === companyId)) options.push({ value: companyId, label: companyLabel(application.company_snapshot), disabled: true });
  const confirm = () => {
    if (!selected || mutation.pending) return;
    const body = { company_id: selected.company_id, version: application.version };
    const content = JSON.stringify(body);
    if (attempt.current.content !== content) attempt.current = { content, key: newRequestKey() };
    void mutation.run(() => billingApplicationApi.confirmCompany(application.id, { ...body, idempotency_key: attempt.current.key }), onChanged);
  };
  return <section className="billing-detail-guide" aria-label={replacing ? "更换开票主体" : "确认开票主体"}>
    <div className="billing-detail-guide-row">
      <div className="billing-detail-guide-text">{replacing ? <span>更换开票主体：选择新的主体后重新确认。</span> : <><Tag color="gold">待确认</Tag><span>请先确认本申请的开票主体，确认后才能登记发票。</span></>}</div>
      <Space wrap className="billing-detail-guide-controls"><Select aria-label="公司主体" placeholder="选择公司主体" showSearch filterOption={false} onSearch={setSearch} value={companyId} onChange={setCompanyId} loading={!state.data && !state.error} disabled={mutation.pending} style={{ width: 280, maxWidth: "100%" }} options={options} /><Button type="primary" disabled={!selected} loading={mutation.pending} onClick={confirm}>确认主体</Button>{replacing && <Button disabled={mutation.pending} onClick={onCancel}>取消更换</Button>}</Space>
    </div>
    {selected && previewChanged && <div className="billing-detail-guide-preview">{application.company_confirmed && <Typography.Text strong>待确认</Typography.Text>}<FactGrid items={companyFactItems(selected)} /></div>}
    {state.error && <ResourceState error={state.error} reload={state.reload} />}
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
  </section>;
}

type InvoiceFields = { invoice_no: string; issued_on: string; invoice_type?: string; invoice_serial_number?: string; is_tax_inclusive?: boolean; quantity?: string; unit_price?: string; tax_rate?: string };
function ApplicationInvoiceEditor({ application, onChanged, onDenied }: { application: BillingApplication; onChanged: () => void; onDenied: (error: Error) => void }) {
  const [open, setOpen] = useState(false);
  const [file, setFile] = useState<number | null>(null);
  const [uploading, setUploading] = useState(false);
  const [validation, setValidation] = useState("");
  const [form] = Form.useForm<InvoiceFields>();
  const mutation = useMutation(error => { setOpen(false); onDenied(error); });
  const attempt = useRef({ content: "", key: "" });
  const access = application.field_access;
  const uploadProjectId = application.members[0]?.project_id;
  const allowed = !application.needs_reconfirmation && application.can_create_invoice && uploadProjectId != null && uploadProjectId > 0 && access?.amount?.read === "full" && ["invoice_no", "issued_on", "invoice_file"].every(key => canEditField(access, key));
  if (!allowed) return !application.company_confirmed && application.can_confirm_company && access?.amount?.read === "full" ? <Tooltip title="请先确认开票主体"><span className="billing-detail-disabled-action"><Button type="primary" disabled>登记发票</Button></span></Tooltip> : null;
  const save = (values: InvoiceFields) => {
    if (!allowed || uploading || mutation.pending) return;
    if (file == null) { setValidation("请上传真实发票文件后确认开票"); return; }
    const body = { application_id: application.id, version: application.version, invoice_no: values.invoice_no.trim(), issued_on: values.issued_on, invoice_file_id: file, ...editablePayload(access, { invoice_type: values.invoice_type?.trim(), invoice_serial_number: values.invoice_serial_number?.trim(), is_tax_inclusive: values.is_tax_inclusive, quantity: values.quantity?.trim() || undefined, unit_price: values.unit_price?.trim() || undefined, tax_rate: values.tax_rate?.trim() || undefined }) };
    const content = JSON.stringify(body);
    if (attempt.current.content !== content) attempt.current = { content, key: newRequestKey() };
    void mutation.run(() => result(erpApi.POST("/api/v1/annotation-projects/settlement/invoices/from-billing-application", { body: { ...body, idempotency_key: attempt.current.key } })), () => { setOpen(false); onChanged(); });
  };
  return <><Button type="primary" onClick={() => { mutation.reset(); form.resetFields(); setFile(null); setValidation(""); setOpen(true); }}>登记发票</Button>
    <Modal title={`申请 #${application.id} · 登记一张发票`} open={open} width={680} onCancel={() => { if (!mutation.pending && !uploading) { mutation.reset(); setOpen(false); } }} onOk={() => form.submit()} okText="确认登记" confirmLoading={mutation.pending} okButtonProps={{ disabled: uploading }} destroyOnHidden>
      <Typography.Paragraph>{application.members.length} 个验收批次 · 整票金额 {billingAmount(application.total_amount)} 元</Typography.Paragraph>
      {(mutation.error || validation) && <Alert type="error" title={validation || mutation.error?.message} />}
      <Form form={form} layout="vertical" onFinish={save} disabled={mutation.pending}>
        <Form.Item name="invoice_no" label="发票号码" rules={[{ required: true, whitespace: true }]}><Input maxLength={128} /></Form.Item>
        <Form.Item name="issued_on" label="开票日期" rules={[{ required: true }]}><DateInput /></Form.Item>
        {([['invoice_serial_number', '发票流水号'], ['invoice_type', '发票类型'], ['quantity', '数量'], ['unit_price', '单价'], ['tax_rate', '开票税点（%）']] as const).filter(([key]) => canEditField(access, key)).map(([key, label]) => <Form.Item key={key} name={key} label={label} rules={key === 'quantity' || key === 'unit_price' ? [{ validator: (_, value?: string) => { const trimmed = value?.trim() ?? ""; if (!trimmed) return Promise.resolve(); return /^(?:0|[1-9]\d{0,13})(?:\.\d{1,4})?$/.test(trimmed) && /[1-9]/.test(trimmed) ? Promise.resolve() : Promise.reject(new Error("请输入大于 0 的数字，不支持前导零，最多 14 位整数和 4 位小数")); } }] : key === 'tax_rate' ? [{ validator: (_, value?: string) => { const trimmed = value?.trim() ?? ""; if (!trimmed) return Promise.resolve(); return /^(?:0|[1-9]\d{0,2})(?:\.\d{1,2})?$/.test(trimmed) && Number(trimmed) <= 100 ? Promise.resolve() : Promise.reject(new Error("税率须为 0—100")); } }] : []}><Input maxLength={128} /></Form.Item>)}
        {canEditField(access, "is_tax_inclusive") && <Form.Item name="is_tax_inclusive" label="是否含税"><Select allowClear options={[{ label: "含税", value: true }, { label: "不含税", value: false }]} /></Form.Item>}
        {canReadField(access, "invoice_file") && <Form.Item label="真实发票文件" required extra="支持选择文件或粘贴截图（PDF ≤20MB；PNG、JPG、WEBP ≤2MB）"><ControlledFileUpload projectId={uploadProjectId!} purpose="INVOICE" value={file} disabled={mutation.pending} defaultPasteTarget onPendingChange={setUploading} onDenied={onDenied} onChange={value => { setFile(value); setValidation(""); }} /></Form.Item>}
      </Form>
    </Modal></>;
}
