import { useCallback, useState } from "react";
import { SearchOutlined } from "@ant-design/icons";
import { Alert, Button, Input, Select, Table, Tabs, Typography, type TableProps } from "antd";
import { EntityListPage } from "@mmos/ui";
import { CodeValue } from "../../shared/presentation/DataValue";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { enumLabel } from "../../shared/presentation/enumPresentation";
import { api, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";
import "./ProjectOverviewPage.css";

type Summary = Schema["ProjectOverviewSummary"];
type OverviewEntry = Schema["ProjectOverviewEntry"];
type Stage = "all" | "applications" | "TRIAL" | "QUOTING" | "OPERATING" | "ACCEPTING"
  | "SETTLING" | "CLOSED" | "ENDED" | "VOIDED" | "CANCELLED" | "invoices";
type Status = OverviewEntry["status"];

const stageStatuses: Record<Exclude<Stage, "all" | "invoices">, Status[]> = {
  applications: ["SUBMITTED"],
  TRIAL: ["WAITING_TRIAL", "TRIAL", "TRIAL_SUCCEEDED", "RETROSPECTIVE", "TRIAL_FAILED"],
  QUOTING: ["QUOTING"], OPERATING: ["ESTABLISHED", "OPERATING"],
  ACCEPTING: ["ACCEPTING"], SETTLING: ["SETTLING"], CLOSED: ["CLOSED"],
  ENDED: ["ENDED"], VOIDED: ["VOIDED"], CANCELLED: ["CANCELLED"],
};

const stageCards: { key: Stage; label: string; field?: keyof Summary }[] = [
  { key: "applications", label: "立项申请（待审核）", field: "applications" },
  { key: "TRIAL", label: "试标", field: "trials" },
  { key: "QUOTING", label: "报价", field: "quotations" },
  { key: "OPERATING", label: "项目执行", field: "operating" },
  { key: "ACCEPTING", label: "验收", field: "accepting" },
  { key: "invoices", label: "开票" },
];

const phaseLabels: Partial<Record<OverviewEntry["status"], string>> = {
  SUBMITTED: "立项申请",
  WAITING_TRIAL: "试标", TRIAL: "试标", TRIAL_SUCCEEDED: "试标",
  RETROSPECTIVE: "试标", TRIAL_FAILED: "试标", QUOTING: "报价",
  ESTABLISHED: "项目执行", OPERATING: "项目执行", ACCEPTING: "验收",
  SETTLING: "结算", CLOSED: "已结项", ENDED: "已结束",
  VOIDED: "已作废", CANCELLED: "已取消",
};

export function ProjectOverviewPage({ navigate }: {
  navigate: (path: string) => void;
}) {
  const [stage, setStage] = useState<Stage>("all");
  const [typedSearch, setTypedSearch] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<Status>();
  const [page, setPage] = useState(1);

  const summaryLoader = useCallback(
    (signal: AbortSignal) => api.projectOverviewSummary(search, status, signal),
    [search, status],
  );
  const summary = useResource(summaryLoader);
  const projectsLoader = useCallback(
    (signal: AbortSignal) => stage === "invoices"
      ? Promise.resolve({ count: 0, items: [] as OverviewEntry[] })
      : api.projectOverview({
      search,
      offset: (page - 1) * 20,
      limit: 20,
      stage: stage === "all" ? undefined : stage,
      status,
      }, signal),
    [search, page, stage, status],
  );
  const projects = useResource(projectsLoader);
  const changeStage = (next: Stage) => { setStage(next); setStatus(undefined); setPage(1); };
  const stageOptions = [
    { value: "all", label: "全部阶段" },
    ...stageCards.map(({ key, label }) => ({ value: key, label })),
    { value: "SETTLING", label: "结算" }, { value: "CLOSED", label: "已结项" },
    { value: "ENDED", label: "已结束" }, { value: "VOIDED", label: "已作废" },
    { value: "CANCELLED", label: "已取消" },
  ];
  const statusOptions = (stage === "all" ? Object.values(stageStatuses).flat()
    : stage === "invoices" ? [] : stageStatuses[stage]).map((value) => ({
    value, label: enumLabel(value === "SUBMITTED" ? "application" : "project", value),
  }));

  const openDetail = (row: OverviewEntry) => navigate(row.kind === "APPLICATION"
    ? `/applications/${row.application_id}` : `/projects/${row.project_id}`);

  const columns: NonNullable<TableProps<OverviewEntry>["columns"]> = [
    { title: "项目编号", dataIndex: "project_code", key: "code", width: 170,
      render: (value: string | null) => <CodeValue value={value} /> },
    { title: "项目名称", key: "name", width: 280,
      render: (_: unknown, row: OverviewEntry) => <div className="project-overview-name">
        <Button type="link" onClick={() => openDetail(row)}>{row.project_name}</Button>
        <Typography.Text type="secondary">{row.customer_name} · {row.pm_name}</Typography.Text>
      </div> },
    { title: "阶段", key: "phase", width: 120,
      render: (_: unknown, row: OverviewEntry) => phaseLabels[row.status] ?? "—" },
    { title: "项目状态", dataIndex: "status", key: "status", width: 130,
      render: (value: string, row: OverviewEntry) => <EnumTag
        domain={row.kind === "APPLICATION" ? "application" : "project"} value={value}
      /> },
    { title: "开票状态", key: "invoice", width: 130,
      render: () => <Typography.Text type="secondary">暂未接入</Typography.Text> },
    { title: "到账状态", key: "receivable", width: 130,
      render: () => <Typography.Text type="secondary">暂未接入</Typography.Text> },
    { title: "提醒", key: "notice", width: 90, render: () => "—" },
    { title: "操作", key: "action", width: 90,
      render: (_: unknown, row: OverviewEntry) => <Button type="link" onClick={() => openDetail(row)}>详情</Button> },
  ];

  const tabItems = [
    { key: "all", label: `全部 ${summary.data ? summary.data.projects + summary.data.applications : "—"}` },
    ...stageCards.map(({ key, label, field }) => ({
      key,
      label: `${label} ${field && summary.data ? summary.data[field] : "—"}`,
    })),
  ];

  return <EntityListPage
    title="项目总览"
    description="只显示当前账号有权查看的项目；可在各阶段查看项目状态与进展。"
  >
    <div className="project-overview-cards" aria-label="项目阶段统计">
      {stageCards.map(({ key, label, field }) => <button
        className={`project-overview-card${stage === key ? " is-active" : ""}`}
        key={key}
        type="button"
        aria-pressed={stage === key}
        onClick={() => changeStage(key)}
      >
        <span>{label}</span>
        <strong>{field ? (summary.data ? summary.data[field] : "—") : "暂未接入"}</strong>
      </button>)}
    </div>
    {summary.error && <Alert type="error" showIcon title="阶段统计加载失败" action={<Button onClick={summary.reload}>重试</Button>} />}
    <section className="project-overview-panel" aria-label="项目列表">
      <div className="project-overview-toolbar">
        <Input.Search
          aria-label="搜索项目"
          prefix={<SearchOutlined aria-hidden />}
          placeholder="搜索项目名称、编号、客户或 PM"
          allowClear
          value={typedSearch}
          onChange={(event) => setTypedSearch(event.target.value)}
          onSearch={(value) => { setSearch(value.trim()); setPage(1); }}
        />
        <Select<Stage>
          aria-label="项目阶段" value={stage} options={stageOptions}
          onChange={changeStage} className="project-overview-stage-filter"
        />
        <Select<Status>
          aria-label="项目状态" placeholder="全部状态" allowClear
          value={status} options={statusOptions} disabled={stage === "invoices"}
          onChange={(value) => { setStatus(value); setPage(1); }}
          className="project-overview-status-filter"
        />
      </div>
      <Tabs
        activeKey={stage}
        onChange={(key) => changeStage(key as Stage)}
        items={tabItems.some(({ key }) => key === stage) ? tabItems : [
          ...tabItems, { key: stage, label: stageOptions.find(({ value }) => value === stage)?.label },
        ]}
        className="project-overview-tabs"
      />
      {stage === "invoices"
        ? <div className="project-overview-unavailable">开票数据暂未接入，当前无法统计或筛选。</div>
        : <div className="project-overview-section">
          {!projects.data ? <ResourceState error={projects.error} reload={projects.reload} />
            : <Table<OverviewEntry>
              rowKey="row_key"
              dataSource={projects.data.items}
              columns={columns}
              scroll={{ x: 1170 }}
              locale={{ emptyText: "暂无项目" }}
              pagination={{
                current: page, pageSize: 20, total: projects.data.count,
                showSizeChanger: false, onChange: setPage,
              }}
            />}
        </div>}
    </section>
  </EntityListPage>;
}
