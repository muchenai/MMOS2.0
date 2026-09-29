import { useCallback, useState } from "react";
import { Button, Input, Table } from "antd";
import { EntityListPage, FilterPanel, ValueTag } from "@enterprise-erp/ui";
import { api, type Project } from "./api";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CodeValue } from "../../shared/presentation/DataValue";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";

const projectPhases: Partial<Record<Project["status"], string>> = {
  WAITING_TRIAL: "试标准备阶段",
  TRIAL: "试标阶段",
  TRIAL_SUCCEEDED: "试标阶段",
  TRIAL_FAILED: "试标阶段",
  RETROSPECTIVE: "复盘阶段",
  QUOTING: "报价阶段",
  ESTABLISHED: "立项阶段",
  OPERATING: "执行阶段",
  ACCEPTING: "验收阶段",
  SETTLING: "结算阶段",
  CLOSED: "已结项",
  ENDED: "已结束",
  VOIDED: "已作废",
  CANCELLED: "已取消",
};

export function ProjectList({
  manageAll,
  navigate,
  quoting = false,
}: {
  manageAll: boolean;
  navigate: (path: string) => void;
  quoting?: boolean;
}) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const loader = useCallback(
    (signal: AbortSignal) =>
      api.projects({ search, offset: (page - 1) * 20, limit: 20,
        ...(quoting ? { status: "QUOTING" as const } : {}) }, signal),
    [search, page, quoting],
  );
  const state = useResource(loader);
  const projectCodeColumn = {
    title: "项目编号", dataIndex: "project_code", fixed: "left" as const,
    render: (value: string) => <CodeValue value={value} />,
  };
  const projectNameColumn = {
    title: "项目名称", dataIndex: "project_name", fixed: "left" as const,
    render: (value: string, row: Project) => (
      <Button type="link" onClick={() => navigate(`/projects/${row.project_id}`)}>{value}</Button>
    ),
  };
  const quotationColumns = [
    { ...projectCodeColumn, fixed: undefined },
    { ...projectNameColumn, fixed: undefined },
    { title: "客户", dataIndex: "customer_name" },
    { title: "PM", dataIndex: "pm_name" },
    { title: "业务类型", dataIndex: "business_type", render: (value: string) => <ValueTag label={value || "—"} detail={value || undefined} /> },
    { title: "密级标记", dataIndex: "confidentiality_level", render: (value: string) => <ValueTag label={value || "—"} detail={value ? "密级仅作标记，不控制访问权限" : undefined} /> },
    { title: "状态", dataIndex: "status", render: (value: string) => <EnumTag domain="project" value={value} /> },
  ];
  const masterColumns = [
    projectCodeColumn,
    projectNameColumn,
    { title: "客户", dataIndex: "customer_name" },
    { title: "PM", dataIndex: "pm_name" },
    { title: "任务类型", dataIndex: "business_type", render: (value: string) => <ValueTag label={value || "—"} detail={value || undefined} /> },
    { title: "项目状态", dataIndex: "status", render: (value: string) => <EnumTag domain="project" value={value} /> },
    { title: "密级", dataIndex: "confidentiality_level", render: (value: string) => <ValueTag label={value || "—"} detail={value ? "密级仅作标记，不控制访问权限" : undefined} /> },
    { title: "风险等级", dataIndex: "risk_level", render: (value: string | null) => <ValueTag label={value || "—"} detail={value || undefined} /> },
    { title: "起始日期", dataIndex: "started_on", render: (value: string | null) => value || "—" },
    { title: "结束日期", dataIndex: "ended_on", render: (value: string | null) => value || "—" },
    { title: "项目阶段", render: (_: unknown, row: Project) => <ValueTag label={projectPhases[row.status] ?? "—"} /> },
  ];
  return (
    <EntityListPage
      title={quoting ? "报价管理" : "项目主库"}
      description={quoting ? "查看已通过试标、进入报价阶段的项目。" : "查看权限范围内的项目；每个项目保留独立编号与历史。"}
      actions={
        manageAll && !quoting && (
          <Button type="primary" onClick={() => navigate("/projects/new")}>
            创建项目
          </Button>
        )
      }
    >
      <FilterPanel>
        <Input.Search
          aria-label="搜索项目"
          placeholder="搜索项目编号或名称"
          allowClear
          onSearch={(value) => {
            setSearch(value);
            setPage(1);
            state.reload();
          }}
        />
        <Button onClick={state.reload}>刷新列表</Button>
      </FilterPanel>
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table<Project>
          rowKey="project_id"
          dataSource={state.data.items}
          locale={{ emptyText: "暂无项目" }}
          scroll={{ x: quoting ? 850 : "max-content" }}
          pagination={{
            current: page,
            pageSize: 20,
            total: state.data.count,
            showSizeChanger: false,
            onChange: (value) => {
              setPage(value);
              state.reload();
            },
          }}
          columns={quoting ? quotationColumns : masterColumns}
        />
      )}
    </EntityListPage>
  );
}
