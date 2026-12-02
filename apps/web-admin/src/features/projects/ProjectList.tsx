import { usePilotFilters } from "../../shared/navigation/pilotNavigation";
import { contactNames, customerTypeLabel } from "./customerContactDefinitions";
import { useCallback, useState } from "react";
import { FileTextOutlined, FilterOutlined, SlidersOutlined } from "@ant-design/icons";
import { Button, Checkbox, Input, Modal, Select, Space, Table, Typography, type TableProps } from "antd";
import type { Dayjs } from "dayjs";
import { DateRangePicker, EntityListPage, FilterPanel, ProjectNameCell, StageProgress, StageProgressLegend, ValueTag } from "@mmos/ui";
import { projectStageItems } from "./projectStages";
import { api, type Project, type ProjectQuery } from "./api";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { ProjectGroupLink } from "../project-groups/ProjectGroupLink";
import { enumLabel } from "../../shared/presentation/enumPresentation";
import { CodeValue } from "../../shared/presentation/DataValue";
import { ProjectFilterSelect, type ProjectFilterOption } from "./ProjectFilterSelect";
import { allProjectColumnKeys, defaultProjectColumnKeys, readProjectColumns, saveProjectColumns, type ProjectColumnKey } from "./projectColumnPreferences";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";
import "./project-list.css";
import { useProjectTableDrag } from "./useProjectTableDrag";

// The list filter only accepts current lifecycle statuses; legacy values stay display-only.
// Typed against the query contract so a future server enum change fails type checking here.
type ProjectStatusFilter = NonNullable<ProjectQuery["status"]>;
const filterStatuses: ProjectStatusFilter[] = [
  "TRIAL", "RETROSPECTIVE", "ENDED", "WAITING_QUOTE", "QUOTING", "ESTABLISHED", "WAITING_START",
  "OPERATING", "PAUSED", "STAGE_DELIVERED", "FINAL_DELIVERED", "ACCEPTING", "SETTLING", "CLOSED",
];
const statusOptions = filterStatuses.map((value) => ({ value, label: enumLabel("project", value) }));

const priceFormat = new Intl.NumberFormat("zh-CN", {
  minimumFractionDigits: 3, maximumFractionDigits: 3, useGrouping: false,
});

function displayPrice(summary: Project["quotation_summary"]) {
  if (summary === null) return "—";
  if (summary?.unit_price == null) return "未报价";
  // The API supplies a decimal string. Keep it exact when rounding for display.
  return priceFormat.format(summary.unit_price as `${number}`);
}

const columnLabels: Record<ProjectColumnKey, string> = {
  customer_type: "客户类型", customer_poc: "客户POC", customer_pm: "客户PM", resource_bp: "资源BP",
  project_group: "项目群",
  acceptance_summary: "验收进度", invoice_status: "开票进度", receipt_status: "回款进度", overdue_amount: "逾期未收（元）",
  project_code: "项目编号", project_name: "项目名称",
  pricing_method: "计价方式", unit_price: "价格", pm_name: "PM", business_type: "任务类型", status: "项目状态",
  signing_summary: "签单情况",
  confidentiality_level: "密级", risk_level: "风险等级",
  started_on: "起始日期", ended_on: "结束日期", phase: "项目阶段",
};

type Filters = {
  pending_acceptance?: boolean;
  invoice_status?: ("UNINVOICED" | "PARTIAL" | "INVOICED")[];
  receipt_status?: ("UNPAID" | "PARTIAL" | "PAID")[];
  overdue_only?: boolean;
  status?: ProjectStatusFilter[];
  customer?: string[];
  pm?: string[];
  risk?: string[];
  security?: string[];
};

type ProjectOptionSelections = Partial<Record<"customer" | "pm" | "risk" | "security", ProjectFilterOption[]>>;

const masterStickyLayers = [
  ":scope > .erp-filter-panel",
  ":scope > .erp-table-region > .project-list-summary",
];

export function ProjectList({ manageAll, navigate, quoting = false, userId, canViewFinance = false }: {
  canViewFinance?: boolean;
  manageAll: boolean;
  navigate: (path: string) => void;
  quoting?: boolean;
  userId: number;
}) {
  const [search, setSearch] = usePilotFilters("projectSearch", !quoting);
  const dragHandlers = useProjectTableDrag();
  const [typedSearch, setTypedSearch] = useState(search);
  const [page, setPage] = useState(1);
  const [filters, setFilters] = useState<Filters>({});
  const [filterOptions, setFilterOptions] = useState<ProjectOptionSelections>({});
  const [dates, setDates] = useState<[Dayjs | null, Dayjs | null] | null>(null);
  const [draftFilters, setDraftFilters] = useState<Filters>({});
  const [draftFilterOptions, setDraftFilterOptions] = useState<ProjectOptionSelections>({});
  const [draftDates, setDraftDates] = useState<[Dayjs | null, Dayjs | null] | null>(null);
  const [showFilters, setShowFilters] = useState(false);
  const [visibleKeys, setVisibleKeys] = useState<ProjectColumnKey[]>(() => readProjectColumns(userId));
  const [draftKeys, setDraftKeys] = useState<ProjectColumnKey[]>(visibleKeys);
  const [columnsOpen, setColumnsOpen] = useState(false);
  const importCapability = useResource(api.historicalImportCapabilities, { refreshOnPermissionsChanged: true });

  const updateDraftFilter = <K extends keyof Filters>(key: K, value: Filters[K]) => {
    setDraftFilters((current) => ({ ...current, [key]: Array.isArray(value) && !value.length ? undefined : value }));
  };
  const updateDraftFilterOptions = (key: keyof ProjectOptionSelections, values: string[] | undefined, options: ProjectFilterOption[] | undefined) => {
    updateDraftFilter(key as keyof Filters, values as Filters[keyof Filters]);
    setDraftFilterOptions((current) => ({ ...current, [key]: options ?? [] }));
  };
  const openFilters = () => {
    setDraftFilters(filters);
    setDraftFilterOptions(filterOptions);
    setDraftDates(dates);
    setShowFilters(true);
  };
  const applyDraftFilters = () => {
    setFilters(draftFilters);
    setFilterOptions(draftFilterOptions);
    setDates(draftDates);
    setPage(1);
    setShowFilters(false);
  };
  const resetDraftFilters = () => {
    setDraftFilters({});
    setDraftFilterOptions({});
    setDraftDates(null);
  };
  const clear = () => {
    setTypedSearch("");
    setSearch("");
    setFilters({});
    setFilterOptions({});
    setDates(null);
    setDraftFilters({});
    setDraftFilterOptions({});
    setDraftDates(null);
    setShowFilters(false);
    setPage(1);
  };
  const loader = useCallback((signal: AbortSignal) => {
    const query: ProjectQuery = { search, offset: (page - 1) * 20, limit: 20 };
    if (quoting) {
      query.status = "QUOTING";
    } else {
      query.pending_acceptance = filters.pending_acceptance;
      query.overdue_only = filters.overdue_only;
      if (filters.status?.length === 1) query.status = filters.status[0];
      else if (filters.status?.length) query.statuses = filters.status;
      if (canViewFinance && filters.invoice_status?.length === 1) query.invoice_status = filters.invoice_status[0];
      else if (canViewFinance && filters.invoice_status?.length) query.invoice_statuses = filters.invoice_status;
      if (canViewFinance && filters.receipt_status?.length === 1) query.receipt_status = filters.receipt_status[0];
      else if (canViewFinance && filters.receipt_status?.length) query.receipt_statuses = filters.receipt_status;
      if (filters.customer?.length === 1) query.customer_id = Number(filters.customer[0]);
      else if (filters.customer?.length) query.customer_ids = filters.customer.map(Number);
      if (filters.pm?.length === 1) query.pm_id = Number(filters.pm[0]);
      else if (filters.pm?.length) query.pm_ids = filters.pm.map(Number);
      if (filters.risk?.length === 1) query.risk_level = filters.risk[0];
      else if (filters.risk?.length) query.risk_levels = filters.risk;
      if (filters.security?.length === 1) query.confidentiality_level = filters.security[0];
      else if (filters.security?.length) query.confidentiality_levels = filters.security;
      query.date_from = dates?.[0]?.format("YYYY-MM-DD");
      query.date_to = dates?.[1]?.format("YYYY-MM-DD");
    }
    return api.projects(query, signal);
  }, [search, page, quoting, filters, dates, canViewFinance]);
  const state = useResource(loader, { refreshOnPermissionsChanged: true });

  const projectNameColumn = {
    key: "project_name", title: "项目名称", dataIndex: "project_name", fixed: "left" as const,
    width: 280,
    render: (value: string, row: Project) => <ProjectNameCell name={value} subtitle={row.customer_name} icon={<FileTextOutlined />} onClick={() => navigate(`/projects/${row.project_id}`)} />,
  };
  const masterColumns: NonNullable<TableProps<Project>["columns"]> = [
    { key: "project_group", title: "项目群", width: 150, render: (_: unknown, row: Project) => <ProjectGroupLink state={row.project_group_state} chatId={row.project_group_chat_id} /> },
    { key: "signing_summary", title: "签单情况", width: 96, render: (_: unknown, row: Project) => <ProjectSigningCell projectId={row.project_id} summary={row.signing_summary} navigate={navigate} /> },
    { key: "acceptance_summary", title: "验收进度", dataIndex: "acceptance_summary", render: (value: string) => value || "尚无验收批次" },
    { key: "invoice_status", title: "开票进度", dataIndex: "invoice_status", render: (value: string) => <ValueTag label={({ UNINVOICED: "未开票", PARTIAL: "部分开票", INVOICED: "已开完" } as Record<string, string>)[value] ?? "—"} /> },
    { key: "receipt_status", title: "回款进度", dataIndex: "receipt_status", render: (value: string) => <ValueTag label={({ UNPAID: "未回款", PARTIAL: "部分回款", PAID: "已收齐" } as Record<string, string>)[value] ?? "—"} /> },
    { key: "overdue_amount", title: "逾期未收（元）", dataIndex: "overdue_amount", render: (value: string | null) => value === null || value === undefined ? "—" : <ValueTag label={value} tone={Number(value) > 0 ? "error" : "neutral"} /> },
    { key: "project_code", title: "项目编号", dataIndex: "project_code", fixed: "left", render: (value: string) => <CodeValue value={value} /> },
    projectNameColumn,
    { key: "pricing_method", title: "计价方式", render: (_: unknown, row: Project) => row.quotation_summary === null ? "—" : row.quotation_summary?.pricing_method ?? "未报价" },
    { key: "unit_price", title: "价格", render: (_: unknown, row: Project) => displayPrice(row.quotation_summary) },
    ...(["customer_type", "customer_poc", "customer_pm", "resource_bp"] as const).map(key => ({ key, title: columnLabels[key], dataIndex: key, render: key === "customer_type" ? customerTypeLabel : contactNames })),
    { key: "pm_name", title: "PM", dataIndex: "pm_name" },
    { key: "business_type", title: "任务类型", dataIndex: "business_type", render: (value: string) => <EnumTag domain="businessType" value={value} /> },
    { key: "status", title: "项目状态", dataIndex: "status", render: (value: string) => <EnumTag domain="project" value={value} /> },
    { key: "confidentiality_level", title: "密级", dataIndex: "confidentiality_level", render: (value: string) => <EnumTag domain="security" value={value} /> },
    { key: "risk_level", title: "风险等级", dataIndex: "risk_level", render: (value: string | null) => <ValueTag label={value || "—"} detail={value || undefined} /> },
    { key: "started_on", title: "起始日期", dataIndex: "started_on", render: (value: string | null) => value || "—" },
    { key: "ended_on", title: "结束日期", dataIndex: "ended_on", render: (value: string | null) => value || "—" },
    { key: "phase", title: "项目阶段", width: 200, render: (_: unknown, row: Project) => <StageProgress items={projectStageItems(row, row.stage_history)} onNavigate={navigate} label={`${row.project_name}的项目阶段`} /> },
  ];
  const quoteColumns: NonNullable<TableProps<Project>["columns"]> = [
    { key: "project_code", title: "项目编号", dataIndex: "project_code", render: (value: string) => <CodeValue value={value} /> },
    { ...projectNameColumn, fixed: undefined },
    { key: "customer_name", title: "客户", dataIndex: "customer_name" },
    { key: "pm_name", title: "PM", dataIndex: "pm_name" },
    { key: "business_type", title: "业务类型", dataIndex: "business_type", render: (value: string) => <EnumTag domain="businessType" value={value} /> },
    { key: "confidentiality_level", title: "密级标记", dataIndex: "confidentiality_level", render: (value: string) => <EnumTag domain="security" value={value} /> },
    { key: "status", title: "状态", dataIndex: "status", render: (value: string) => <EnumTag domain="project" value={value} /> },
  ];
  const activeFilter = Boolean(search || Object.values(filters).some(value => Array.isArray(value) ? value.length > 0 : Boolean(value)) || dates?.[0] || dates?.[1]);
  const filterCount = Object.values(filters).filter(value => Array.isArray(value) ? value.length > 0 : Boolean(value)).length + (dates?.[0] || dates?.[1] ? 1 : 0);

  return <div {...(quoting ? {} : dragHandlers)} className={quoting ? "project-master-page" : "project-master-page project-master-sticky"}><EntityListPage
    variant="commercial"
    title={quoting ? "报价管理" : "项目主库"}
    description={quoting ? "查看已通过试标、进入报价阶段的项目。" : undefined}
    showHeader={quoting}
    className="erp-split-list erp-sticky-list"
    stickyLayers={quoting ? undefined : masterStickyLayers}
    filters={<FilterPanel>
      <Input.Search
        aria-label="搜索项目"
        placeholder={quoting ? "搜索项目编号或名称" : "搜索编号、名称、客户或 PM"}
        allowClear
        value={typedSearch}
        onChange={(event) => setTypedSearch(event.target.value)}
        onSearch={(value) => { setSearch(value.trim()); setPage(1); }}
      />
      {!quoting && <>
        <Button icon={<FilterOutlined aria-hidden />} aria-label="筛选" aria-expanded={showFilters} onClick={openFilters}>{filterCount ? `筛选（${filterCount}）` : "筛选"}</Button>
        {(filterCount > 0 || search) && <Button onClick={clear}>清除筛选</Button>}
        <Button icon={<SlidersOutlined rotate={90} aria-hidden />} onClick={() => { setDraftKeys(visibleKeys); setColumnsOpen(true); }}>列配置</Button>
        {importCapability.data?.allowed && <Button onClick={() => navigate("/projects/historical-import")}>历史项目导入</Button>}
        {manageAll && <Button type="primary" onClick={() => navigate("/projects/new")}>创建项目</Button>}
      </>}

    </FilterPanel>}
  >
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <>
      {!quoting && <div className="project-list-summary">
        <Typography.Text type="secondary">共 {state.data.count} 个项目</Typography.Text>
        <StageProgressLegend items={[
          { tone: "complete", label: "已完成" }, { tone: "active", label: "进行中" },
          { tone: "pending", label: "未开始 / 待确认" }, { tone: "error", label: "试标失败" },
          { tone: "waiting-start", label: "待启动" }, { tone: "paused", label: "已暂停" },
          { tone: "inapplicable", label: "不适用" },
        ]} />
      </div>}
      <Table<Project>
        sticky={!quoting}
        onRow={(row) => clickableRow(() => navigate(`/projects/${row.project_id}`))}
        size="small"
        className="project-master-table"
        rowKey="project_id"
        dataSource={state.data.items}
        locale={{ emptyText: activeFilter && !quoting ? "没有符合条件的项目" : "暂无项目" }}
        scroll={{ x: quoting ? 850 : "max-content" }}
        pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }}
        columns={quoting ? quoteColumns : masterColumns.filter((column) => visibleKeys.includes(column.key as ProjectColumnKey)).sort((a, b) => visibleKeys.indexOf(a.key as ProjectColumnKey) - visibleKeys.indexOf(b.key as ProjectColumnKey))}
      />
    </>}
    {!quoting && <Modal
      title="筛选项目"
      className="project-filter-dialog"
      open={showFilters}
      width={720}
      okText="应用筛选"
      cancelText="取消"
      footer={<Space style={{ width: "100%", justifyContent: "space-between" }}>
        <Button onClick={resetDraftFilters}>清除条件</Button>
        <Space><Button onClick={() => setShowFilters(false)}>取消</Button><Button type="primary" onClick={applyDraftFilters}>应用筛选</Button></Space>
      </Space>}
      onCancel={() => setShowFilters(false)}
      destroyOnHidden
    >
      <div className="project-filter-form">
        <section aria-label="项目条件" className="project-filter-grid">
          <div className="project-filter-field project-filter-wide"><span>项目起止日期</span>
            <DateRangePicker aria-label="项目起止日期" value={draftDates} onChange={setDraftDates} />
          </div>
          <div className="project-filter-field"><span>项目状态</span>
            <Select mode="multiple" maxTagCount="responsive" showSearch={{ optionFilterProp: "label" }} virtual={false} aria-label="项目状态" placeholder="全部状态" allowClear options={statusOptions} value={draftFilters.status} onChange={(value) => updateDraftFilter("status", value)} />
          </div>
          <div className="project-filter-field"><span>客户</span>
            <ProjectFilterSelect kind="customer" label="客户" value={draftFilters.customer} selectedOptions={draftFilterOptions.customer} onChange={(value, options) => updateDraftFilterOptions("customer", value, options)} />
          </div>
          <div className="project-filter-field"><span>项目经理</span>
            <ProjectFilterSelect kind="pm" label="PM" value={draftFilters.pm} selectedOptions={draftFilterOptions.pm} onChange={(value, options) => updateDraftFilterOptions("pm", value, options)} />
          </div>
          <div className="project-filter-field"><span>风险等级</span>
            <ProjectFilterSelect kind="risk" label="风险等级" value={draftFilters.risk} selectedOptions={draftFilterOptions.risk} onChange={(value, options) => updateDraftFilterOptions("risk", value, options)} />
          </div>
          <div className="project-filter-field"><span>密级</span>
            <ProjectFilterSelect kind="security" label="密级" value={draftFilters.security} selectedOptions={draftFilterOptions.security} onChange={(value, options) => updateDraftFilterOptions("security", value, options)} />
          </div>
        </section>
        <section aria-label="验收与财务条件" className="project-filter-secondary">
          {canViewFinance && <div className="project-filter-grid project-filter-finance">
          <div className="project-filter-field"><span>开票进度</span>
            <Select mode="multiple" maxTagCount="responsive" showSearch={{ optionFilterProp: "label" }} aria-label="开票进度筛选" placeholder="全部进度" allowClear value={draftFilters.invoice_status} onChange={(value) => updateDraftFilter("invoice_status", value)} options={[{ value: "UNINVOICED", label: "未开票" }, { value: "PARTIAL", label: "部分开票" }, { value: "INVOICED", label: "已开完" }]} />
          </div>
          <div className="project-filter-field"><span>回款进度</span>
            <Select mode="multiple" maxTagCount="responsive" showSearch={{ optionFilterProp: "label" }} aria-label="回款进度筛选" placeholder="全部进度" allowClear value={draftFilters.receipt_status} onChange={(value) => updateDraftFilter("receipt_status", value)} options={[{ value: "UNPAID", label: "未回款" }, { value: "PARTIAL", label: "部分回款" }, { value: "PAID", label: "已收齐" }]} />
          </div>
          </div>}
          <div className="project-filter-checks">
            <Checkbox checked={draftFilters.pending_acceptance ?? false} onChange={(e) => updateDraftFilter("pending_acceptance", e.target.checked)}>有待处理验收</Checkbox>
            {canViewFinance && <Checkbox checked={draftFilters.overdue_only ?? false} onChange={(e) => updateDraftFilter("overdue_only", e.target.checked)}>存在逾期回款</Checkbox>}
          </div>
        </section>
      </div>
    </Modal>}
    {!quoting && <Modal
      title="配置列表字段"
      open={columnsOpen}
      okText="应用配置"
      cancelButtonProps={{ "aria-label": "取消" }}
      onOk={() => { setVisibleKeys(saveProjectColumns(userId, draftKeys)); setColumnsOpen(false); }}
      onCancel={() => setColumnsOpen(false)}
      destroyOnHidden
    >
      <Typography.Paragraph type="secondary">选择要显示的字段。项目编号和项目名称始终显示。</Typography.Paragraph>
      <Checkbox.Group className="project-column-options" value={draftKeys} onChange={(values) => setDraftKeys(values as ProjectColumnKey[])}>
        {allProjectColumnKeys.map((key) => <Checkbox key={key} value={key} disabled={key === "project_code" || key === "project_name"}>{columnLabels[key]}</Checkbox>)}
      </Checkbox.Group>
      <Button type="link" onClick={() => setDraftKeys([...defaultProjectColumnKeys])}>恢复默认</Button>
    </Modal>}
  </EntityListPage></div>;
}
import { clickableRow } from "@mmos/ui";
import { ProjectSigningCell } from "./detail/ProjectSigning";
