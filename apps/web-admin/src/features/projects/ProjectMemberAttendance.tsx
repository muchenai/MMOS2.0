import { type ReactNode, useCallback, useState } from "react";
import { Button, DatePicker, Segmented, Space, Table, Typography } from "antd";
import dayjs from "dayjs";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { api } from "./api";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";

export function ProjectMemberAttendance({ projectId, children }: { projectId: number; children?: ReactNode }) {
  const [view, setView] = useState("月度出勤");
  return <>
    {children && <Segmented value={view} options={["月度出勤", "出勤明细"]} onChange={setView} />}
    {children && view === "出勤明细" ? children : <MemberMonth projectId={projectId} />}
  </>;
}

function MemberMonth({ projectId }: { projectId: number }) {
  const [month, setMonth] = useState(() => formatDateTime(new Date().toISOString()).slice(0, 7));
  const [opened, setOpened] = useState(false);
  return <section aria-label="项目出勤">
    <Space>
      <DatePicker picker="month" aria-label="出勤月份" value={dayjs(month + "-01")} allowClear={false}
        onChange={value => { if (value) setMonth(value.format("YYYY-MM")); }} />
      {!opened && <Button onClick={() => setOpened(true)}>查看 PM 月度出勤</Button>}
    </Space>
    {opened && <MonthRows key={month} projectId={projectId} month={month} />}
  </section>;
}

function MonthRows({ projectId, month }: { projectId: number; month: string }) {
  const [page, setPage] = useState(1);
  const { data, error, reload } = useResource(useCallback((signal: AbortSignal) =>
    api.memberAttendance(projectId, month, (page - 1) * 20, signal),
  [projectId, month, page]), { refreshOnPermissionsChanged: true });
  if (!data) return <ResourceState error={error} reload={reload} />;
  return <>
    {data.count > 0 && <Typography.Paragraph>
      {data.missing_count ? "已知小计" : "合计"} {data.total_days ?? "—"} 天
    </Typography.Paragraph>}
    <Table size="small" rowKey="id" dataSource={data.items} locale={{ emptyText: "暂无记录" }}
      pagination={{ current: page, total: data.count, pageSize: 20, showSizeChanger: false, onChange: setPage }}
      columns={[
        { title: "月份", render: () => month },
        { title: "姓名", dataIndex: "name" },
        { title: "出勤天数", render: (_, item) => item.attendance_days ?? "—" },
        { title: "生效时间", dataIndex: "effective_at", render: formatDateTime },
      ]} />
  </>;
}
