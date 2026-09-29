import { useCallback, useState } from "react";
import { Button, Input, Table, Tag } from "antd";
import { EntityListPage, FilterPanel } from "@enterprise-erp/ui";
import { api } from "./api";
import { projectStatusLabel } from "./fieldDefinitions";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";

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
  return (
    <EntityListPage
      title={quoting ? "报价管理" : "项目管理"}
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
        <Table
          rowKey="project_id"
          dataSource={state.data.items}
          locale={{ emptyText: "暂无项目" }}
          scroll={{ x: 850 }}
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
          columns={[
            { title: "项目编号", dataIndex: "project_code" },
            {
              title: "项目名称",
              dataIndex: "project_name",
              render: (value: string, row) => (
                <Button
                  type="link"
                  onClick={() => navigate(`/projects/${row.project_id}`)}
                >
                  {value}
                </Button>
              ),
            },
            { title: "客户", dataIndex: "customer_name" },
            { title: "PM", dataIndex: "pm_name" },
            { title: "业务类型", dataIndex: "business_type" },
            { title: "密级标记", dataIndex: "confidentiality_level" },
            {
              title: "状态",
              dataIndex: "status",
              render: (value: string) => <Tag>{projectStatusLabel(value)}</Tag>,
            },
          ]}
        />
      )}
    </EntityListPage>
  );
}
