import { useCallback, useState } from "react";
import { Alert, Button, Table } from "antd";
import { ValueTag } from "@enterprise-erp/ui";
import { CodeValue } from "../../shared/presentation/DataValue";
import { api, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";

type Requirement = Schema["RequirementListItem"];

function ClaimableRequirements({
  search,
  navigate,
}: {
  search: string;
  navigate: (path: string) => void;
}) {
  const [page, setPage] = useState(1);
  const loader = useCallback(
    (signal: AbortSignal) =>
      api.availableRequirements({ search, offset: (page - 1) * 20, limit: 20 }, signal),
    [search, page],
  );
  const state = useResource(loader);

  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;

  return (
    <Table<Requirement>
      rowKey="id"
      dataSource={state.data.items}
      locale={{ emptyText: "暂无可申请的需求" }}
      scroll={{ x: 720 }}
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
        { title: "需求 ID", dataIndex: "requirement_code", render: (value: string | null, row) => <CodeValue value={value ?? row.id} /> },
        { title: "项目名称", dataIndex: "name" },
        { title: "客户编号", dataIndex: "customer_id", render: (value: number | null) => <CodeValue value={value} /> },
        { title: "任务类型", dataIndex: "business_type", render: (value: string) => <ValueTag label={value || "—"} detail={value || undefined} /> },
        {
          title: "操作",
          key: "action",
          render: (_, row) => (
            <Button type="link" onClick={() => navigate(`/requirements/${row.id}`)}>
              查看并申请
            </Button>
          ),
        },
      ]}
    />
  );
}

export function AvailableRequirementsTable({
  canClaim,
  search,
  navigate,
}: {
  canClaim: boolean;
  search: string;
  navigate: (path: string) => void;
}) {
  if (!canClaim)
    return <Alert type="info" title="当前账号尚未关联有效内部人员，关联后才能发起申请。" />;
  return <ClaimableRequirements search={search} navigate={navigate} />;
}
