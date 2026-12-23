import { useCallback, useMemo, useState } from "react";
import { Alert, Button, Drawer, Pagination, Segmented, Table, Tag, Typography } from "antd";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { spaLinkProps } from "../../shared/navigation/spaLink";
import { peopleDashboardApi, type PeopleDashboardDetailsQuery, type PeopleDashboardQuery } from "./peopleDashboardApi";
import {
  attributedName, detailEventLabel, eventLabels, scopeText, sourceLabel, stateLabel, type EventType,
} from "./peopleDashboardPresentation";

const pageSize = 20;
const dateTitles: Record<EventType, string> = { active: "统计日期", hire: "入职日期", leave: "离职日期" };
const eventOptions = (Object.keys(eventLabels) as EventType[]).map(value => ({ value, label: eventLabels[value] }));

export type DetailsRequest = {
  eventType: EventType;
  query: PeopleDashboardQuery & { date_from: string; date_to: string };
  group?: { key: string; label: string };
};

/** Person-level drill-down for a dashboard card, trend point or structure group, opened on demand. */
export function PeopleDashboardDetails({ request, onClose, navigate }: { request: DetailsRequest; onClose: () => void; navigate?: (path: string) => void }) {
  const [eventType, setEventType] = useState<EventType>(request.eventType);
  const [page, setPage] = useState(1);
  const query = useMemo<PeopleDashboardDetailsQuery>(() => ({
    ...request.query,
    ...(request.group ? { group_key: request.group.key } : {}),
    event_type: eventType, offset: (page - 1) * pageSize, limit: pageSize,
  }), [eventType, page, request.group, request.query]);
  const { date_from, date_to } = request.query;
  const period = request.group && eventType === "active" ? `统计时点 ${date_to}` : scopeText(date_from, date_to);
  const details = useResource(
    useCallback((signal: AbortSignal) => peopleDashboardApi.details(query, signal), [query]),
    { preserveDataOnReload: true, preserveDataOnError: true, refreshOnPermissionsChanged: true },
  );
  return (
    <Drawer open size="large" title={`${eventLabels[eventType]}明细`} onClose={onClose} destroyOnHidden
      className="people-dashboard-details"
      footer={details.data ? <div className="people-dashboard-details-footer">
        <Pagination size="small" current={page} pageSize={pageSize} total={details.data.count} showSizeChanger={false} onChange={setPage} />
        <span className="erp-scroll-list-total">共 {details.data.count} 条 · {details.data.people_count} 人</span>
      </div> : undefined}>
      <div className="people-dashboard-details-toolbar">
        <Segmented aria-label="明细类型" options={eventOptions} value={eventType}
          onChange={value => { setEventType(value as EventType); setPage(1); }} />
        <Typography.Text type="secondary">{request.group && `${request.group.label} · `}{period}</Typography.Text>
      </div>
      {details.error && details.data && <Alert type="error" showIcon title="明细刷新失败，显示上次结果" action={<Button onClick={details.reload}>重试</Button>} />}
      {!details.data ? <ResourceState error={details.error} reload={details.reload} /> : <Table
        aria-label={`${eventLabels[eventType]}明细`}
        size="small"
        loading={details.loading}
        rowKey={row => `${row.event_type}-${row.person_id}-${row.business_date}-${row.source_id ?? "none"}`}
        dataSource={details.data.items}
        pagination={false}
        scroll={{ x: 1104 }}
        tableLayout="fixed"
        locale={{ emptyText: `当前期间没有${eventLabels[eventType]}记录` }}
        columns={[
          { title: "员工编号", dataIndex: "employee_no", width: 120, className: "people-dashboard-employee-no", render: (value: string | null) => value ?? "—" },
          {
            title: "姓名",
            dataIndex: "name",
            width: 96,
            ellipsis: { showTitle: true },
            render: (value: string, row) =>
              row.person_id ? (
                <a
                  {...spaLinkProps(`/people/${row.person_id}`, path => {
                    onClose();
                    if (navigate) {
                      navigate(path);
                    } else if (typeof window !== "undefined") {
                      window.history.pushState(null, "", path);
                      window.dispatchEvent(new PopStateEvent("popstate"));
                    }
                  })}
                >
                  {value}
                </a>
              ) : (
                value
              ),
          },
          { title: "类型", dataIndex: "event_type", width: 64, render: detailEventLabel },
          { title: dateTitles[eventType], dataIndex: "business_date", width: 104 },
          { title: "周期", dataIndex: "period", width: 84 },
          { title: "部门", dataIndex: "department_name", width: 120, ellipsis: { showTitle: true }, render: (value: string | null, row) => attributedName(value, row.department_id, row.attribution) },
          { title: "岗位", dataIndex: "position_name", width: 120, ellipsis: { showTitle: true }, render: (value: string | null, row) => attributedName(value, row.position_id, row.attribution) },
          { title: "在岗天数", dataIndex: "on_duty_days", width: 80, align: "right", render: (value: number | null) => value ?? "待核实" },
          { title: "人员主库新增日期", dataIndex: "person_created_on", width: 132, render: (value: string | null) => value ?? "—" },
          { title: "来源", dataIndex: "source_type", width: 192, render: (value: string, row) => <span className="people-dashboard-source">{sourceLabel(value)}{row.validity !== "VALID" && <Tag className="people-dashboard-state-tag">{stateLabel(row.validity)}</Tag>}</span> },
        ]}
      />}
    </Drawer>
  );
}
