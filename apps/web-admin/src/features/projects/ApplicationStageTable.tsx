import { useCallback, useState } from "react";
import { Button, Space, Table, Typography } from "antd";
import { ValueTag } from "@enterprise-erp/ui";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CodeValue } from "../../shared/presentation/DataValue";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { api, type ApplicationStage, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";

type Application = Schema["InitiationApplicationOut"];

export function ApplicationStageTable({
  stage,
  search,
  pmId,
  navigate,
}: {
  stage: ApplicationStage;
  search: string;
  pmId?: number;
  navigate: (path: string) => void;
}) {
  const [page, setPage] = useState(1);
  const loader = useCallback(
    (signal: AbortSignal) =>
      api.applications({ stage, search, pm_id: pmId, offset: (page - 1) * 20, limit: 20 }, signal),
    [stage, search, pmId, page],
  );
  const state = useResource(loader);

  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;

  return (
    <Table<Application>
      rowKey="id"
      dataSource={state.data.items}
      locale={{ emptyText: stage === "ACTIONABLE" ? "暂无待完善申请" : "暂无申请" }}
      scroll={{ x: 900 }}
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
        { title: "项目编号", key: "project_code", render: (_, row) => <CodeValue value={row.project_code} /> },
        {
          title: "项目名称",
          key: "project_name",
          render: (_, row) => String(row.snapshot.project_name ?? row.snapshot.name ?? "—"),
        },
        { title: "客户", key: "customer", render: (_, row) => String(row.snapshot.customer_name ?? "—") },
        { title: "PM", key: "pm", render: (_, row) => String(row.snapshot.pm_name ?? `#${row.responsible_pm_id}`) },
        { title: "任务类型", key: "task_type", render: (_, row) => row.snapshot.task_type ? <ValueTag label={String(row.snapshot.task_type)} detail={String(row.snapshot.task_type)} /> : <Typography.Text type="secondary">—</Typography.Text> },
        { title: "申请状态", dataIndex: "status", render: (value: string) => <EnumTag domain="application" value={value} /> },
        { title: "更新时间", dataIndex: "updated_at", render: formatDateTime },
        {
          title: "操作",
          key: "action",
          render: (_, row) => (
            <Space><Button
              type="link"
              onClick={() => navigate(
                stage === "APPROVED" && row.project_id
                  ? `/projects/${row.project_id}`
                  : `/applications/${row.id}`,
              )}
            >
              {stage === "ACTIONABLE" ? "继续填写" : stage === "APPROVED" ? "查看项目" : "查看申请"}
            </Button>{row.can_review && row.todo_id && <Button type="link" onClick={() => navigate(`/todos/${row.todo_id}`)}>前往待办处理</Button>}</Space>
          ),
        },
      ]}
    />
  );
}
