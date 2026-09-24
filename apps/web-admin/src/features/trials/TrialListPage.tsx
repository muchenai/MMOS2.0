import { useCallback, useState } from "react";
import { Button, Input, Table, Tabs, Tag } from "antd";
import { EntityListPage, FilterPanel } from "@enterprise-erp/ui";
import { ResourceState, useResource } from "../../shared/resource";
import { api, type Project } from "../projects/api";
import { projectStatusLabel } from "../projects/fieldDefinitions";

const PAGE_SIZE = 20;
const tabs = [
  { key: "ALL", label: "全部" },
  { key: "TRIAL", label: "试标中" },
  { key: "TRIAL_SUCCEEDED", label: "试标成功" },
  { key: "RETROSPECTIVE", label: "待复盘" },
  { key: "TRIAL_FAILED", label: "试标失败" },
  { key: "WAITING_TRIAL", label: "待试标" },
];

function openTrial(row: Project, navigate: (path: string) => void) {
  navigate(
    row.status === "WAITING_TRIAL"
      ? `/projects/${row.project_id}`
      : `/projects/${row.project_id}/trial`,
  );
}

function actionLabel(row: Project, manageAll: boolean) {
  if (row.status === "WAITING_TRIAL") return "查看项目";
  if (!manageAll && row.status === "TRIAL") return "登记结果";
  if (manageAll && row.status === "RETROSPECTIVE") return "处理复盘";
  return "查看试标";
}

export function TrialListPage({
  manageAll,
  navigate,
}: {
  manageAll: boolean;
  navigate: (path: string) => void;
}) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState("ALL");
  const loader = useCallback(
    (signal: AbortSignal) =>
      api.projects(
        {
          search,
          offset: (page - 1) * PAGE_SIZE,
          limit: PAGE_SIZE,
          lifecycle: "trial",
          ...(status === "ALL" ? {} : { status }),
        },
        signal,
      ),
    [page, search, status],
  );
  const state = useResource(loader);

  return (
    <EntityListPage
      title={manageAll ? "试标管理" : "我的试标"}
      description={
        manageAll
          ? "查看权限范围内的全部试标项目。结果纠正和复盘完成仅 PMO 可处理。"
          : "只显示你负责的试标项目。试标中的项目由负责 PM 登记成功或失败。"
      }
    >
      <FilterPanel>
        <Tabs
          activeKey={status}
          onChange={(value) => {
            setStatus(value);
            setPage(1);
            state.reload();
          }}
          items={tabs}
        />
        <Input.Search
          aria-label="搜索试标"
          placeholder="搜索项目编号或名称"
          allowClear
          onSearch={(value) => {
            setSearch(value.trim());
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
          locale={{ emptyText: "暂无试标项目" }}
          scroll={{ x: 980 }}
          onRow={(row) => ({
            onClick: () => openTrial(row, navigate),
            style: { cursor: "pointer" },
          })}
          pagination={{
            current: page,
            pageSize: PAGE_SIZE,
            total: state.data.count,
            showSizeChanger: false,
            onChange: (value) => {
              setPage(value);
              state.reload();
            },
          }}
          columns={[
            { title: "项目编号", dataIndex: "project_code" },
            { title: "项目名称", dataIndex: "project_name" },
            { title: "客户", dataIndex: "customer_name" },
            { title: "PM", dataIndex: "pm_name" },
            { title: "业务类型", dataIndex: "business_type" },
            {
              title: "试标状态",
              dataIndex: "status",
              render: (value: string) => <Tag>{projectStatusLabel(value)}</Tag>,
            },
            {
              title: "操作",
              key: "action",
              render: (_, row) => (
                <Button
                  type="link"
                  onClick={(event) => {
                    event.stopPropagation();
                    openTrial(row, navigate);
                  }}
                >
                  {actionLabel(row, manageAll)}
                </Button>
              ),
            },
          ]}
        />
      )}
    </EntityListPage>
  );
}
