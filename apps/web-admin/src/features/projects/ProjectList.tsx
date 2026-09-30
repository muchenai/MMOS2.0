import { useCallback, useState } from "react";
import { FilterOutlined, SlidersOutlined } from "@ant-design/icons";
import { Button, Checkbox, DatePicker, Input, Modal, Select, Table, Typography, type TableProps } from "antd";
import type { Dayjs } from "dayjs";
import { EntityListPage, FilterPanel, StageProgress, StageProgressLegend, ValueTag } from "@mmos/ui";
import { projectStageItems } from "./projectStages";
import { api, type Project } from "./api";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { enumLabel } from "../../shared/presentation/enumPresentation";
import { CodeValue } from "../../shared/presentation/DataValue";
import { ProjectFilterSelect } from "./ProjectFilterSelect";
import { defaultProjectColumnKeys, readProjectColumns, saveProjectColumns, type ProjectColumnKey } from "./projectColumnPreferences";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";

const projectPhases: Partial<Record<Project["status"], string>> = {
  WAITING_TRIAL: "试标准备阶段", TRIAL: "试标阶段", TRIAL_SUCCEEDED: "试标阶段",
  TRIAL_FAILED: "试标阶段", RETROSPECTIVE: "复盘阶段", QUOTING: "报价阶段",
  ESTABLISHED: "立项阶段", OPERATING: "执行阶段", ACCEPTING: "验收阶段",
  SETTLING: "结算阶段", CLOSED: "已结项", ENDED: "已结束",
  VOIDED: "已作废", CANCELLED: "已取消",
};

const statusOptions = (Object.keys(projectPhases) as Project["status"][]).map((value) => ({ value, label: enumLabel("project", value) }));

const columnLabels: Record<ProjectColumnKey, string> = {
  project_code: "项目编号", project_name: "项目名称", customer_name: "客户",
  pm_name: "PM", business_type: "任务类型", status: "项目状态",
  confidentiality_level: "密级", risk_level: "风险等级",
  started_on: "起始日期", ended_on: "结束日期", phase: "项目阶段",
};

type Filters = {
  status?: Project["status"];
  customer?: string;
  pm?: string;
  risk?: string;
  security?: string;
};

export function ProjectList({ manageAll, navigate, quoting = false, userId }: {
  manageAll: boolean;
  navigate: (path: string) => void;
  quoting?: boolean;
  userId: number;
}) {
  const [typedSearch, setTypedSearch] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [filters, setFilters] = useState<Filters>({});
  const [dates, setDates] = useState<[Dayjs | null, Dayjs | null] | null>(null);
  const [showFilters, setShowFilters] = useState(false);
  const [visibleKeys, setVisibleKeys] = useState<ProjectColumnKey[]>(() => readProjectColumns(userId));
  const [draftKeys, setDraftKeys] = useState<ProjectColumnKey[]>(visibleKeys);
  const [columnsOpen, setColumnsOpen] = useState(false);

  const updateFilter = <K extends keyof Filters>(key: K, value: Filters[K]) => {
    setFilters((current) => ({ ...current, [key]: value }));
    setPage(1);
  };
  const clear = () => {
    setTypedSearch("");
    setSearch("");
    setFilters({});
    setDates(null);
    setPage(1);
  };
  const loader = useCallback((signal: AbortSignal) => api.projects({
    search, offset: (page - 1) * 20, limit: 20,
    ...(quoting ? { status: "QUOTING" as const } : {
      status: filters.status,
      customer_id: filters.customer ? Number(filters.customer) : undefined,
      pm_id: filters.pm ? Number(filters.pm) : undefined,
      risk_level: filters.risk,
      confidentiality_level: filters.security,
      date_from: dates?.[0]?.format("YYYY-MM-DD"),
      date_to: dates?.[1]?.format("YYYY-MM-DD"),
    }),
  }, signal), [search, page, quoting, filters, dates]);
  const state = useResource(loader);

  const projectNameColumn = {
    key: "project_name", title: "项目名称", dataIndex: "project_name", fixed: "left" as const,
    render: (value: string, row: Project) => <Button type="link" onClick={() => navigate(`/projects/${row.project_id}`)}>{value}</Button>,
  };
  const masterColumns: NonNullable<TableProps<Project>["columns"]> = [
    { key: "project_code", title: "项目编号", dataIndex: "project_code", fixed: "left", render: (value: string) => <CodeValue value={value} /> },
    projectNameColumn,
    { key: "customer_name", title: "客户", dataIndex: "customer_name" },
    { key: "pm_name", title: "PM", dataIndex: "pm_name" },
    { key: "business_type", title: "任务类型", dataIndex: "business_type", render: (value: string) => <ValueTag label={value || "—"} detail={value || undefined} /> },
    { key: "status", title: "项目状态", dataIndex: "status", render: (value: string) => <EnumTag domain="project" value={value} /> },
    { key: "confidentiality_level", title: "密级", dataIndex: "confidentiality_level", render: (value: string) => <ValueTag label={value || "—"} detail={value ? "密级仅作标记，不控制访问权限" : undefined} /> },
    { key: "risk_level", title: "风险等级", dataIndex: "risk_level", render: (value: string | null) => <ValueTag label={value || "—"} detail={value || undefined} /> },
    { key: "started_on", title: "起始日期", dataIndex: "started_on", render: (value: string | null) => value || "—" },
    { key: "ended_on", title: "结束日期", dataIndex: "ended_on", render: (value: string | null) => value || "—" },
    { key: "phase", title: "项目阶段", width: 200, render: (_: unknown, row: Project) => <StageProgress items={projectStageItems(row)} onNavigate={navigate} label={`${row.project_name}的项目阶段`} /> },
  ];
  const quoteColumns: NonNullable<TableProps<Project>["columns"]> = [
    { key: "project_code", title: "项目编号", dataIndex: "project_code", render: (value: string) => <CodeValue value={value} /> },
    { ...projectNameColumn, fixed: undefined },
    { key: "customer_name", title: "客户", dataIndex: "customer_name" },
    { key: "pm_name", title: "PM", dataIndex: "pm_name" },
    { key: "business_type", title: "业务类型", dataIndex: "business_type", render: (value: string) => <ValueTag label={value || "—"} detail={value || undefined} /> },
    { key: "confidentiality_level", title: "密级标记", dataIndex: "confidentiality_level", render: (value: string) => <ValueTag label={value || "—"} detail={value ? "密级仅作标记，不控制访问权限" : undefined} /> },
    { key: "status", title: "状态", dataIndex: "status", render: (value: string) => <EnumTag domain="project" value={value} /> },
  ];
  const activeFilter = Boolean(search || Object.values(filters).some(Boolean) || dates?.[0] || dates?.[1]);

  return <EntityListPage
    title={quoting ? "报价管理" : "项目主库"}
    description={quoting ? "查看已通过试标、进入报价阶段的项目。" : "查看权限范围内的项目；每个项目保留独立编号与历史。"}
    actions={manageAll && !quoting && <Button type="primary" onClick={() => navigate("/projects/new")}>创建项目</Button>}
  >
    <FilterPanel>
      <Input.Search
        aria-label="搜索项目"
        placeholder={quoting ? "搜索项目编号或名称" : "搜索编号、名称、客户或 PM"}
        allowClear
        value={typedSearch}
        onChange={(event) => setTypedSearch(event.target.value)}
        onSearch={(value) => { setSearch(value.trim()); setPage(1); }}
      />
      {!quoting && <>
        <Button icon={<FilterOutlined aria-hidden />} aria-label="筛选" aria-expanded={showFilters} onClick={() => setShowFilters((current) => !current)}>筛选</Button>
        <Button icon={<SlidersOutlined rotate={90} aria-hidden />} onClick={() => { setDraftKeys(visibleKeys); setColumnsOpen(true); }}>列配置</Button>
      </>}
      <Button onClick={state.reload}>刷新列表</Button>
    </FilterPanel>
    {!quoting && showFilters && <FilterPanel onClear={clear}>
      <DatePicker.RangePicker aria-label="项目起止日期" value={dates} onChange={(value) => { setDates(value); setPage(1); }} />
      <Select aria-label="项目状态" placeholder="项目状态" allowClear options={statusOptions} value={filters.status} onChange={(value) => updateFilter("status", value)} style={{ minWidth: 150 }} />
      <ProjectFilterSelect kind="customer" label="客户" value={filters.customer} onChange={(value) => updateFilter("customer", value)} />
      <ProjectFilterSelect kind="pm" label="PM" value={filters.pm} onChange={(value) => updateFilter("pm", value)} />
      <ProjectFilterSelect kind="risk" label="风险等级" value={filters.risk} onChange={(value) => updateFilter("risk", value)} />
      <ProjectFilterSelect kind="security" label="密级" value={filters.security} onChange={(value) => updateFilter("security", value)} />
    </FilterPanel>}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <>
      {!quoting && <div className="project-list-summary">
        <Typography.Text type="secondary">共 {state.data.count} 个项目</Typography.Text>
        <StageProgressLegend items={[
          { tone: "complete", label: "已完成" }, { tone: "active", label: "进行中" },
          { tone: "pending", label: "未开始 / 待确认" }, { tone: "error", label: "试标失败" },
        ]} />
      </div>}
      <Table<Project>
        className="project-master-table"
        rowKey="project_id"
        dataSource={state.data.items}
        locale={{ emptyText: activeFilter && !quoting ? "没有符合条件的项目" : "暂无项目" }}
        scroll={{ x: quoting ? 850 : "max-content" }}
        pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }}
        columns={quoting ? quoteColumns : masterColumns.filter((column) => visibleKeys.includes(column.key as ProjectColumnKey))}
      />
    </>}
    {!quoting && <Modal
      title="配置列表字段"
      open={columnsOpen}
      okText="应用配置"
      cancelButtonProps={{ "aria-label": "取消" }}
      onOk={() => { setVisibleKeys(saveProjectColumns(userId, draftKeys)); setColumnsOpen(false); }}
      onCancel={() => setColumnsOpen(false)}
      destroyOnHidden
    >
      <Typography.Paragraph type="secondary">选择要显示的字段。项目编号、项目名称和项目阶段始终显示。</Typography.Paragraph>
      <Checkbox.Group className="project-column-options" value={draftKeys} onChange={(values) => setDraftKeys(values as ProjectColumnKey[])}>
        {defaultProjectColumnKeys.map((key) => <Checkbox key={key} value={key} disabled={key === "project_code" || key === "project_name" || key === "phase"}>{columnLabels[key]}</Checkbox>)}
      </Checkbox.Group>
      <Button type="link" onClick={() => setDraftKeys([...defaultProjectColumnKeys])}>恢复默认</Button>
    </Modal>}
  </EntityListPage>;
}
