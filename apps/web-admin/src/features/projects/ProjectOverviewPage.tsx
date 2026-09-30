import { useCallback, useState } from "react";
import { SearchOutlined } from "@ant-design/icons";
import { Alert, Button, Input, Table, Tabs, Typography, type TableProps } from "antd";
import { EntityListPage } from "@enterprise-erp/ui";
import { CodeValue } from "../../shared/presentation/DataValue";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { api, type Project, type Schema } from "./api";
import { ApplicationStageTable } from "./ApplicationStageTable";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";
import "./ProjectOverviewPage.css";

type Summary = Schema["ProjectOverviewSummary"];
type Stage = "all" | "applications" | "TRIAL" | "QUOTING" | "OPERATING" | "ACCEPTING" | "invoices";

const stageCards: { key: Stage; label: string; field?: keyof Summary }[] = [
  { key: "applications", label: "立项申请（待审核）", field: "applications" },
  { key: "TRIAL", label: "试标", field: "trials" },
  { key: "QUOTING", label: "报价", field: "quotations" },
  { key: "OPERATING", label: "项目执行", field: "operating" },
  { key: "ACCEPTING", label: "验收", field: "accepting" },
  { key: "invoices", label: "开票" },
];

const phaseLabels: Partial<Record<Project["status"], string>> = {
  WAITING_TRIAL: "试标", TRIAL: "试标", TRIAL_SUCCEEDED: "试标",
  RETROSPECTIVE: "试标", TRIAL_FAILED: "试标", QUOTING: "报价",
  ESTABLISHED: "项目执行", OPERATING: "项目执行", ACCEPTING: "验收",
  SETTLING: "结算", CLOSED: "已结项", ENDED: "已结束",
  VOIDED: "已作废", CANCELLED: "已取消",
};

export function ProjectOverviewPage({ navigate, personId }: {
  navigate: (path: string) => void;
  personId: number | null | undefined;
}) {
  const [stage, setStage] = useState<Stage>("all");
  const [typedSearch, setTypedSearch] = useState("");
  const [search, setSearch] = useState("");
  const [mine, setMine] = useState(false);
  const [page, setPage] = useState(1);

  const summaryLoader = useCallback(
    (signal: AbortSignal) => api.projectOverviewSummary(mine, search, signal),
    [mine, search],
  );
  const summary = useResource(summaryLoader);
  const projectsLoader = useCallback(
    (signal: AbortSignal) => stage === "applications" || stage === "invoices"
      ? Promise.resolve({ count: 0, items: [] as Project[] })
      : api.projects({
      search,
      offset: (page - 1) * 20,
      limit: 20,
      stage: stage === "all" ? undefined : stage,
      pm_id: mine && personId ? personId : undefined,
      }, signal),
    [search, page, stage, mine, personId],
  );
  const projects = useResource(projectsLoader);

  const columns: NonNullable<TableProps<Project>["columns"]> = [
    { title: "项目编号", dataIndex: "project_code", key: "code", width: 170,
      render: (value: string) => <CodeValue value={value} /> },
    { title: "项目名称", key: "name", width: 280,
      render: (_: unknown, row: Project) => <div className="project-overview-name">
        <Button type="link" onClick={() => navigate(`/projects/${row.project_id}`)}>{row.project_name}</Button>
        <Typography.Text type="secondary">{row.customer_name} · {row.pm_name}</Typography.Text>
      </div> },
    { title: "阶段", key: "phase", width: 120,
      render: (_: unknown, row: Project) => phaseLabels[row.status] ?? "—" },
    { title: "项目状态", dataIndex: "status", key: "status", width: 130,
      render: (value: string) => <EnumTag domain="project" value={value} /> },
    { title: "开票状态", key: "invoice", width: 130,
      render: () => <Typography.Text type="secondary">暂未接入</Typography.Text> },
    { title: "到账状态", key: "receivable", width: 130,
      render: () => <Typography.Text type="secondary">暂未接入</Typography.Text> },
    { title: "提醒", key: "notice", width: 90, render: () => "—" },
    { title: "操作", key: "action", width: 90,
      render: (_: unknown, row: Project) => <Button type="link" onClick={() => navigate(`/projects/${row.project_id}`)}>详情</Button> },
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
        onClick={() => { setStage(key); setPage(1); }}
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
        {personId && <Button
          type={mine ? "primary" : "default"}
          aria-pressed={mine}
          onClick={() => { setMine((current) => !current); setPage(1); }}
        >我承接的项目</Button>}
      </div>
      <Tabs
        activeKey={stage}
        onChange={(key) => { setStage(key as Stage); setPage(1); }}
        items={tabItems}
        className="project-overview-tabs"
      />
      {stage === "invoices" ? <div className="project-overview-unavailable">开票数据暂未接入，当前无法统计或筛选。</div>
        : stage === "applications" ? <ApplicationStageTable
          key={`${search}-${mine ? personId : "all"}`}
          stage="PENDING"
          search={search}
          pmId={mine ? personId ?? undefined : undefined}
          navigate={navigate}
        />
          : <>
            {stage === "all" && <div className="project-overview-section">
              <Typography.Title level={5}>待审核立项申请</Typography.Title>
              <ApplicationStageTable
                key={`${search}-${mine ? personId : "all"}`}
                stage="PENDING"
                search={search}
                pmId={mine ? personId ?? undefined : undefined}
                navigate={navigate}
              />
            </div>}
            <div className="project-overview-section">
              {stage === "all" && <Typography.Title level={5}>已创建项目</Typography.Title>}
              {!projects.data ? <ResourceState error={projects.error} reload={projects.reload} />
                : <Table<Project>
              rowKey="project_id"
              dataSource={projects.data.items}
              columns={columns}
              scroll={{ x: 1170 }}
              locale={{ emptyText: "暂无项目" }}
              pagination={{
                current: page, pageSize: 20, total: projects.data.count,
                showSizeChanger: false, onChange: setPage,
              }}
                />}
            </div>
          </>}
    </section>
  </EntityListPage>;
}
