import { useCallback, useState } from "react";
import { Alert, Button, Card, Descriptions, Select, Space } from "antd";
import type { Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { displayValue } from "../attendance/presentation";
import { monthApi } from "./api";
import { MonthSource } from "./MonthSource";
import { MonthEffectiveTable } from "./MonthEffectiveTable";
import { MonthHistory } from "./MonthHistory";
import { MonthSummary } from "./MonthSummary";
import { MonthRosterFill } from "./MonthRosterFill";
import { MonthScopeConfiguration } from "./MonthScopeConfiguration";
import { MonthDuplicates } from "./MonthDuplicates";
import { MonthTabs } from "./MonthTabs";
import "../output-attendance/workspace.css";
import "../attendance/attendance.css";
import "./attendance-month.css";
function SelectedMonth({
  ownerId,
  ownerName,
  month,
  capabilities,
  navigate,
}: {
  ownerId: number;
  ownerName: string;
  month: string;
  capabilities: Schema["AttendanceMonthCapabilities"];
  navigate: (path: string) => void;
}) {
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => monthApi.months(ownerId, month, 0, signal),
      [ownerId, month],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const [tab, setTab] = useState("effective");
  const editable =
    capabilities.ready &&
    capabilities.can_submit &&
    capabilities.selectable_months.includes(month);
  const created = (id: number) => navigate(`/attendance/month-changes/${id}`);
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  const record = state.data.items[0];
  const tabs = [
    { key: "effective", label: "当前有效明细" },
    { key: "history", label: "提交历史" },
    ...(capabilities.can_read
      ? [{ key: "owner-summary", label: "本 PM 人员小计" }]
      : []),
    ...(editable
      ? [
          { key: "source", label: "在线整表" },
          { key: "fill", label: "按对象填补" },
        ]
      : []),
  ];
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      {record && (
        <Descriptions
          size="small"
          column={{ xs: 1, sm: 2, lg: 5 }}
          items={[
            { key: "version", label: "月表版本", children: record.version },
            ...(capabilities.can_read && record.totals
              ? [
                  {
                    key: "count",
                    label: "有效记录",
                    children: record.effective_count,
                  },
                  {
                    key: "projects",
                    label: "项目出勤天数",
                    children: displayValue(record.totals.project_days),
                  },
                  {
                    key: "departments",
                    label: "部门出勤天数",
                    children: displayValue(record.totals.department_days),
                  },
                  {
                    key: "missing",
                    label: "出勤缺项数",
                    children: record.totals.missing_count,
                  },
                ]
              : []),
          ]}
        />
      )}
      <MonthTabs value={tab} onChange={setTab} items={tabs} label="月表内容" />
      {tab === "effective" &&
        (capabilities.can_read ? (
          record ? (
            <MonthEffectiveTable
              monthId={record.id}
              ownerName={ownerName}
              month={month}
              writable={editable}
              changed={created}
            />
          ) : (
            <Alert
              type="info"
              title="本月尚无有效出勤，可从在线整表或按对象填补开始。"
            />
          )
        ) : (
          <Alert type="info" title="有效明细需要独立读取权限。" />
        ))}
      {tab === "history" &&
        (record ? (
          <MonthHistory monthId={record.id} navigate={navigate} />
        ) : (
          <Alert type="info" title="本月尚无提交历史。" />
        ))}
      {tab === "owner-summary" && capabilities.can_read && (
        <MonthSummary month={month} ownerId={ownerId} />
      )}
      {tab === "source" && editable && (
        <MonthSource
          ownerId={ownerId}
          month={month}
          onCreated={created}
          onDenied={state.deny}
        />
      )}
      {tab === "fill" && editable && (
        <MonthRosterFill
          ownerId={ownerId}
          month={month}
          onCreated={created}
          onDenied={state.deny}
        />
      )}
      <Button onClick={state.reload}>刷新月表</Button>
    </Space>
  );
}
export function AttendanceMonthWorkspace({
  capabilities,
  navigate,
}: {
  capabilities: Schema["AttendanceMonthCapabilities"];
  navigate: (path: string) => void;
}) {
  const canOpenMonth = capabilities.can_read || capabilities.can_submit;
  const [month, setMonth] = useState(capabilities.selectable_months[0] || ""),
    [chosenOwner, setChosenOwner] = useState<number>(),
    [tab, setTab] = useState(
      canOpenMonth
        ? "month"
        : capabilities.can_manage_scope
          ? "scope"
          : "global-summary",
    );
  const owners = useResource(
    useCallback(
      (signal: AbortSignal) =>
        canOpenMonth
          ? monthApi.owners(month, signal)
          : Promise.resolve({ items: [], total: 0 }),
      [month, canOpenMonth],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const ownerId = owners.data?.items.some((item) => item.id === chosenOwner)
    ? chosenOwner
    : owners.data?.items.find(
        (item) => item.id === capabilities.default_owner_pm_id,
      )?.id || owners.data?.items[0]?.id;
  const ownerName =
    owners.data?.items.find((item) => item.id === ownerId)?.name || "";
  return (
    <Card className="oa-work-card attendance-month" variant="borderless">
      <div className="oa-toolbar">
        <strong>PM 月度出勤</strong>
        {canOpenMonth && (
          <Space wrap>
            <Button onClick={owners.reload}>刷新归属列表</Button>
          </Space>
        )}
      </div>
      {!capabilities.ready && (
        <Alert
          type="warning"
          title={
            capabilities.readiness_message ||
            "旧数据迁移预检尚未完成，月表当前只读。请先处理归属、冲突及在途审批。"
          }
        />
      )}
      {canOpenMonth && (
        <div className="attendance-month-selectors">
          <label>
            归属 PM
            <Select
              aria-label="归属 PM"
              value={ownerId}
              loading={owners.loading}
              options={
                owners.data?.items.map((item) => ({
                  value: item.id,
                  label: item.name,
                })) || []
              }
              placeholder="选择已授权 PM"
              onChange={setChosenOwner}
            />
          </label>
          <label>
            统计月
            <InputMonth
              value={month}
              onChange={(value) => {
                setMonth(value);
                setChosenOwner(undefined);
              }}
            />
          </label>
        </div>
      )}
      <MonthTabs
        label="出勤查看范围"
        value={tab}
        onChange={setTab}
        items={[
          ...(canOpenMonth ? [{ key: "month", label: "月表明细" }] : []),
          ...(capabilities.can_view_summary
            ? [{ key: "global-summary", label: "全量人员月度汇总" }]
            : []),
          ...(capabilities.can_reconcile_duplicates
            ? [{ key: "duplicates", label: "疑似重复核对" }]
            : []),
          ...(capabilities.can_manage_scope
            ? [{ key: "scope", label: "责任范围配置" }]
            : []),
        ]}
      />
      {canOpenMonth &&
        tab === "month" &&
        (!owners.data ? (
          <ResourceState error={owners.error} reload={owners.reload} />
        ) : ownerId ? (
          <SelectedMonth
            key={`${ownerId}:${month}`}
            ownerId={ownerId}
            ownerName={ownerName}
            month={month}
            capabilities={capabilities}
            navigate={navigate}
          />
        ) : (
          <Alert
            type="info"
            title="当前月份暂无已授权归属 PM，请确认责任范围及 PA 代提范围。"
          />
        ))}
      {tab === "global-summary" && capabilities.can_view_summary && (
        <MonthSummary key={month} month={month} />
      )}
      {tab === "duplicates" && capabilities.can_reconcile_duplicates && (
        <MonthDuplicates
          key={month}
          month={month}
          writable={capabilities.ready}
        />
      )}
      {tab === "scope" && capabilities.can_manage_scope && (
        <MonthScopeConfiguration writable={capabilities.ready} />
      )}
    </Card>
  );
}
function InputMonth({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <input
      className="attendance-select"
      aria-label="统计月"
      type="month"
      value={value}
      onChange={(event) => {
        if (event.target.value) onChange(event.target.value);
      }}
    />
  );
}
