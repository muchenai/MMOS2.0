import { useCallback, useState } from "react";
import { Alert, Button, Table, Typography } from "antd";
import { ProjectNameCell } from "@mmos/ui";
import { FileTextOutlined } from "@ant-design/icons";
import { useClampPage } from "../../shared/navigation/usePersistedState";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CodeValue } from "../../shared/presentation/DataValue";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { api, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";

type Candidate = Schema["ApplicationCandidate"];

export function ApplicationCandidatesTable({
  search,
  canClaim,
  pmoInitiation = false,
  page: controlledPage,
  onPageChange,
  navigate,
}: {
  search: string;
  canClaim: boolean;
  pmoInitiation?: boolean;
  page?: number;
  onPageChange?: (page: number) => void;
  navigate: (path: string) => void;
}) {
  const [localPage, setLocalPage] = useState(1);
  const page = controlledPage ?? localPage;
  const setPage = onPageChange ?? setLocalPage;
  const loader = useCallback(
    (signal: AbortSignal) =>
      api.applicationCandidates({ search, offset: (page - 1) * 20, limit: 20 }, signal),
    [search, page],
  );
  const state = useResource(loader, { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  useClampPage(state.data?.count, page, 20, setPage);

  return (
    <>
      {!pmoInitiation && (!canClaim || state.data?.can_claim === false) && (
        <Alert type="info" showIcon title="请先关联有效内部人员。" />
      )}
      {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : (
        <Table<Candidate> sticky
          onRow={(row) => clickableRow(() => navigate(row.kind === "REQUIREMENT" ? `/requirements/${row.requirement_id}` : `/applications/${row.application_id}`))}
          size="small"
          rowKey="row_key"
          dataSource={state.data.items}
          locale={{ emptyText: "暂无可申请项目或待完善申请" }}
          scroll={{ x: 1230 }}
          pagination={{
            current: page,
            pageSize: 20,
            total: state.data.count,
            showSizeChanger: false,
            onChange: setPage,
          }}
          columns={[
            { title: "立项类型", width: 110, dataIndex: "project_type", render: value => value === "SUBPROJECT" ? "子项目立项" : "主项目立项" },
            { title: "需求编号", width: 220, dataIndex: "requirement_code", render: (value: string | null) => <CodeValue value={value} /> },
            { title: "项目名称", width: 260, render: (_, row) => <ProjectNameCell name={row.project_name} subtitle={row.customer_name} icon={<FileTextOutlined />} onClick={() => navigate(row.kind === "REQUIREMENT" ? `/requirements/${row.requirement_id}` : `/applications/${row.application_id}`)} /> },
            { title: "客户", width: 140, dataIndex: "customer_name" },
            { title: "PM", width: 100, dataIndex: "pm_name", render: (value: string) => value || "—" },
            {
              title: "任务类型", width: 100, dataIndex: "task_type",
              render: (value: string) => value
                ? <EnumTag domain="businessType" value={value} />
                : <Typography.Text type="secondary">—</Typography.Text>,
            },
            {
              title: "状态", width: 100, key: "status",
              render: (_, row) => <EnumTag domain={row.kind === "REQUIREMENT" ? "requirement" : "application"} value={row.status} />,
            },
            { title: "更新时间", width: 160, dataIndex: "updated_at", render: formatDateTime },
            {
              title: "操作", width: 150, fixed: "right", key: "action",
              render: (_, row) => (
                <Button type="link" onClick={() => navigate(
                  row.kind === "REQUIREMENT"
                    ? `/requirements/${row.requirement_id}`
                    : `/applications/${row.application_id}`,
                )}>
                  {row.kind === "REQUIREMENT" ? pmoInitiation ? "查看需求" : "查看并申请" : "继续填写"}
                </Button>
              ),
            },
          ]}
        />
      )}
    </>
  );
}
import { clickableRow } from "@mmos/ui";
