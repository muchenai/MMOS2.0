import { useCallback, useState } from "react";
import { Button, Input, Table, Tabs, Tag } from "antd";
import { EntityListPage, FilterPanel } from "@enterprise-erp/ui";
import { ResourceState, useResource } from "../../shared/resource";
import {
  applicationApi,
  type Application,
  type ApplicationQuery,
  type ApplicationStatus,
} from "./api";

const PAGE_SIZE = 20;
const statusLabels: Record<ApplicationStatus, string> = {
  EDITING: "编辑中",
  SUBMITTED: "待审核",
  RETURNED: "已退回",
  APPROVED: "已通过",
  WITHDRAWN: "已撤回",
  CREATED: "已创建项目",
};

function snapshotText(application: Application, key: string): string {
  const value = application.snapshot[key];
  return typeof value === "string" || typeof value === "number"
    ? String(value)
    : "-";
}

function timestamp(value: Application["submitted_at"]): string {
  return value
    ? new Date(value).toLocaleString("zh-CN", { hour12: false })
    : "—";
}

function nextAction(row: Application, manageAll: boolean) {
  if (manageAll && row.status === "SUBMITTED") return "审核";
  if (!manageAll && (row.status === "EDITING" || row.status === "RETURNED"))
    return "继续处理";
  return "查看";
}

export function ApplicationListPage({
  manageAll,
  navigate,
}: {
  manageAll: boolean;
  navigate: (path: string) => void;
}) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState<ApplicationStatus | "ALL">(
    manageAll ? "SUBMITTED" : "ALL",
  );
  const loader = useCallback(
    (signal: AbortSignal) => {
      const query: ApplicationQuery = {
        search,
        offset: (page - 1) * PAGE_SIZE,
        limit: PAGE_SIZE,
        ...(status === "ALL" ? {} : { status }),
      };
      return applicationApi.list(query, signal);
    },
    [page, search, status],
  );
  const state = useResource(loader);

  return (
    <EntityListPage
      title={manageAll ? "立项审核" : "我的申请"}
      description={
        manageAll
          ? "查看和审核权限范围内的立项申请。"
          : "查看自己负责的立项申请及处理进度。"
      }
    >
      <FilterPanel>
        <Tabs
          activeKey={status}
          onChange={(value) => {
            setStatus(value as ApplicationStatus | "ALL");
            setPage(1);
            state.reload();
          }}
          items={[
            { key: "ALL", label: "全部申请" },
            { key: "SUBMITTED", label: "待审核" },
            { key: "EDITING", label: "编辑中" },
            { key: "RETURNED", label: "已退回" },
            { key: "APPROVED", label: "已通过" },
            { key: "WITHDRAWN", label: "已撤回" },
            { key: "CREATED", label: "已创建项目" },
          ]}
        />
        <Input.Search
          aria-label="搜索申请"
          placeholder="搜索项目、需求或 PM"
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
        <Table<Application>
          rowKey="id"
          dataSource={state.data.items}
          locale={{ emptyText: "暂无申请" }}
          scroll={{ x: 1420 }}
          onRow={(row) => ({
            onClick: () => navigate(`/applications/${row.id}`),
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
            {
              title: "申请编号",
              dataIndex: "id",
              render: (value: Application["id"]) => `#${value}`,
            },
            {
              title: "项目名称",
              key: "project_name",
              render: (_, row) =>
                snapshotText(row, "project_name") === "-"
                  ? snapshotText(row, "name")
                  : snapshotText(row, "project_name"),
            },
            { title: "来源需求", dataIndex: "requirement_name" },
            {
              title: "负责 PM",
              key: "responsible_pm",
              render: (_, row) =>
                `${row.responsible_pm_name} · ${row.responsible_pm_employee_no}`,
            },
            {
              title: "用途",
              key: "purpose",
              render: (_, row) => snapshotText(row, "purpose"),
            },
            {
              title: "状态",
              dataIndex: "status",
              render: (value: ApplicationStatus) => (
                <Tag>{statusLabels[value]}</Tag>
              ),
            },
            { title: "提交时间", dataIndex: "submitted_at", render: timestamp },
            { title: "更新时间", dataIndex: "updated_at", render: timestamp },
            { title: "项目编号", dataIndex: "project_code", render: (value) => value ?? "-" },
            { title: "版本", dataIndex: "version" },
            {
              title: "处理",
              key: "action",
              render: (_, row) => (
                <Button
                  type="link"
                  onClick={(event) => {
                    event.stopPropagation();
                    navigate(`/applications/${row.id}`);
                  }}
                >
                  {nextAction(row, manageAll)}
                </Button>
              ),
            },
          ]}
        />
      )}
    </EntityListPage>
  );
}
