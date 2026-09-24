import { useCallback, useState } from "react";
import { Button, Table, Tag } from "antd";
import { EntityListPage } from "@enterprise-erp/ui";
import { api, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";

type Application = Schema["InitiationApplicationOut"];

export function ApplicationList({ navigate }: { navigate: (path: string) => void }) {
  const [page, setPage] = useState(1);
  const loader = useCallback(
    (signal: AbortSignal) => api.applications({ offset: (page - 1) * 20, limit: 20 }, signal),
    [page],
  );
  const state = useResource(loader);

  return (
    <EntityListPage title="立项申请" description="查看权限范围内的立项申请。">
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table<Application>
          rowKey="id"
          dataSource={state.data.items}
          locale={{ emptyText: "暂无立项申请" }}
          scroll={{ x: 760 }}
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
            { title: "申请编号", dataIndex: "id" },
            { title: "来源需求", dataIndex: "requirement_id" },
            {
              title: "项目名称",
              key: "project_name",
              render: (_, row) => (
                <Button type="link" onClick={() => navigate(`/applications/${row.id}`)}>
                  {String(row.snapshot.project_name ?? row.snapshot.name ?? "")}
                </Button>
              ),
            },
            { title: "责任 PM", dataIndex: "responsible_pm_id" },
            { title: "状态", dataIndex: "status", render: (value: string) => <Tag>{value}</Tag> },
            {
              title: "更新时间",
              dataIndex: "updated_at",
              render: (value: string) => new Date(value).toLocaleString(),
            },
          ]}
        />
      )}
    </EntityListPage>
  );
}
