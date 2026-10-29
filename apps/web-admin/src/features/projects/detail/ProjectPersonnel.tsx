import { useCallback, useEffect, type ReactNode } from "react";
import { Flex, Table, Tag, Typography, type TableColumnsType } from "antd";
import { api, ApiError, type Schema } from "../api";
import { useResource } from "../useResource";
import { ResourceState } from "../ResourceState";

type Person = Schema["ProjectPersonnelOut"];
const identityColumns: TableColumnsType<Person> = [
  { title: "员工编号", dataIndex: "employee_no", width: 160, render: (value: string) => value || "—" },
  { title: "姓名", dataIndex: "name", width: 140 },
  { title: "职位", dataIndex: "position", width: 220, render: (value: string) => value || "—" },
];
const configuredColumns: TableColumnsType<Person> = [
  ...identityColumns,
  { title: "项目角色", dataIndex: "roles", width: 160, render: (roles: string[]) => roles.length ? roles.map(role => <Tag key={role}>{role}</Tag>) : "—" },
  { title: "来源", dataIndex: "sources", width: 160, render: (sources?: string[]) => sources?.filter(source => source !== "产出同步").map(source => <Tag key={source}>{source}</Tag>) },
];
const outputColumns: TableColumnsType<Person> = [
  ...identityColumns,
  { title: "产出工作类型", dataIndex: "work_types", width: 170, render: (values?: string[]) => values?.join("、") || "—" },
  { title: "首次参与日期", dataIndex: "first_work_date", width: 130, render: (value?: string | null) => value || "—" },
  { title: "最近参与日期", dataIndex: "last_work_date", width: 130, render: (value?: string | null) => value || "—" },
];

function PersonnelSection({ title, rows, columns, actions, width }: { title: string; rows: Person[]; columns: TableColumnsType<Person>; actions?: ReactNode; width: number }) {
  return <Flex vertical gap={12} role="group" aria-label={title}>
    <Flex align="center" justify="space-between" wrap gap={12}>
      <Flex align="center" gap={8}>
        <Typography.Title level={5} style={{ margin: 0 }}>{title}</Typography.Title>
        <Typography.Text type="secondary">{rows.length} 人</Typography.Text>
      </Flex>
      {actions}
    </Flex>
    <Table<Person> bordered rowKey="key" size="small" dataSource={rows} columns={columns}
      scroll={{ x: width }} locale={{ emptyText: `暂无${title}` }}
      pagination={{ defaultPageSize: 10, pageSizeOptions: [10, 20, 50], showSizeChanger: true, hideOnSinglePage: rows.length <= 10, showTotal: total => `共 ${total} 人` }} />
  </Flex>;
}

export function ProjectPersonnel({ projectId, onDenied, configuredActions }: { projectId: number; onDenied: (error: Error) => void; configuredActions?: ReactNode }) {
  const state = useResource(useCallback((signal: AbortSignal) => api.projectPersonnel(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  useEffect(() => {
    if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error);
  }, [state.error, onDenied]);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const configured = state.data.filter(person => !person.sources?.length || person.sources.some(source => source !== "产出同步"));
  const output = state.data.filter(person => person.sources?.includes("产出同步"));
  return <Flex vertical gap={28}>
    <PersonnelSection title="配置人员" rows={configured} columns={configuredColumns} actions={configuredActions} width={840} />
    <PersonnelSection title="项目成员" rows={output} columns={outputColumns} width={950} />
  </Flex>;
}
