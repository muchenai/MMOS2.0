import { useCallback, useState } from "react";
import { Button, Space, Table, Typography } from "antd";
import { ProjectNameCell } from "@mmos/ui";
import { FileTextOutlined } from "@ant-design/icons";
import { useClampPage } from "../../shared/navigation/usePersistedState";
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
  page: controlledPage,
  onPageChange,
  navigate,
}: {
  stage: ApplicationStage;
  search: string;
  pmId?: number;
  page?: number;
  onPageChange?: (page: number) => void;
  navigate: (path: string) => void;
}) {
  const [localPage, setLocalPage] = useState(1);
  const page = controlledPage ?? localPage;
  const setPage = onPageChange ?? setLocalPage;
  const loader = useCallback(
    (signal: AbortSignal) =>
      api.applications({ stage, search, pm_id: pmId, offset: (page - 1) * 20, limit: 20 }, signal),
    [stage, search, pmId, page],
  );
  const state = useResource(loader, { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  useClampPage(state.data?.count, page, 20, setPage);

  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;

  return (
    <Table<Application> sticky
      onRow={(row) => clickableRow(() => navigate(stage === "APPROVED" && row.project_id ? `/projects/${row.project_id}` : `/applications/${row.id}`))}
      size="small"
      rowKey="id"
      dataSource={state.data.items}
      locale={{ emptyText: stage === "ACTIONABLE" ? "暂无待完善申请" : "暂无申请" }}
      scroll={{ x: 1350 }}
      pagination={{
        current: page,
        pageSize: 20,
        total: state.data.count,
        showSizeChanger: false,
        onChange: setPage,
      }}
      columns={[
        { title: "立项类型", width: 110, dataIndex: "project_type", render: value => value === "SUBPROJECT" ? "子项目立项" : "主项目立项" },
        { title: "项目编号", width: 220, key: "project_code", render: (_, row) => <CodeValue value={row.project_code} /> },
        {
          title: "项目名称",
          width: 260,
          key: "project_name",
          render: (_, row) => <ProjectNameCell name={String(row.snapshot.project_name ?? row.snapshot.name ?? "—")} subtitle={String(row.snapshot.customer_name ?? "—")} icon={<FileTextOutlined />} onClick={() => navigate(stage === "APPROVED" && row.project_id ? `/projects/${row.project_id}` : `/applications/${row.id}`)} />,
        },
        { title: "客户", width: 140, key: "customer", render: (_, row) => String(row.snapshot.customer_name ?? "—") },
        { title: "PM", width: 100, key: "pm", render: (_, row) => String(row.snapshot.pm_name ?? "姓名未维护") },
        { title: "任务类型", width: 100, key: "task_type", render: (_, row) => row.snapshot.task_type ? <EnumTag domain="businessType" value={String(row.snapshot.task_type)} /> : <Typography.Text type="secondary">—</Typography.Text> },
        { title: "申请状态", width: 100, dataIndex: "status", render: (value: string) => <EnumTag domain="application" value={value} /> },
        { title: "更新时间", width: 160, dataIndex: "updated_at", render: formatDateTime },
        {
          title: "操作",
          width: 270,
          fixed: "right",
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
import { clickableRow } from "@mmos/ui";
