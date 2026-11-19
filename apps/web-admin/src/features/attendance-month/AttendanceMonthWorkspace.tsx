import { monthQuery, monthQueryId, setMonthQuery, clearMonthDetailFilters } from "./navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Dropdown,
  Modal,
  Radio,
  Select,
  Space,
  Steps,
} from "antd";
import { DownOutlined } from "@ant-design/icons";
import { DetailPageHeader, useStickyStack } from "@mmos/ui";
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
import { useAttendanceClockRefresh } from "../attendance-test-clock/context";

const monthLayers = [
  ":scope > .ant-card-body > .attendance-month-selectors",
  ":scope > .ant-card-body > .attendance-month-tabs",
  ":scope > .ant-card-body > .attendance-month-filters",
];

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
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );
  useAttendanceClockRefresh(state.reload);
  const [tab, setTab] = useState(
    monthQuery("tab") || (capabilities.can_read ? "effective" : "history"),
  );
  const [submitting, setSubmitting] = useState(false);
  const [method, setMethod] = useState("source");
  const [submitPending, setSubmitPending] = useState(false);
  const editable =
    capabilities.ready &&
    capabilities.can_submit &&
    capabilities.selectable_months.includes(month);
  useEffect(() => { setMonthQuery({owner: ownerId, month}); }, [ownerId, month]);
  const created = (id: number) => navigate(`/attendance/month-changes/${id}${window.location.search}`);
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  const record = state.data.items[0];
  const tabs = [
    ...(capabilities.can_read ? [{ key: "effective", label: "当月明细" }] : []),
    { key: "history", label: "提交历史" },
    ...(capabilities.can_read
      ? [{ key: "owner-summary", label: "人员小计" }]
      : []),
  ];
  const activeTab = tabs.some((item) => item.key === tab) ? tab : tabs[0].key;
  return (
    <>
      <div className="attendance-month-overview">
        <div className="attendance-month-totals">
          {record?.totals && capabilities.can_read ? (
            <>
              <span>
                有效记录 <strong>{record.effective_count}</strong> 条
              </span>
              <span>
                项目出勤{" "}
                <strong>{displayValue(record.totals.project_days)}</strong> 天
              </span>
              <span>
                部门出勤{" "}
                <strong>{displayValue(record.totals.department_days)}</strong>{" "}
                天
              </span>
              {record.totals.missing_count > 0 && (
                <span>
                  出勤缺项 <strong>{record.totals.missing_count}</strong> 处
                </span>
              )}
            </>
          ) : (
            <span>
              {capabilities.can_read
                ? "本月尚无生效出勤"
                : "可查看提交历史并提报出勤"}
            </span>
          )}
        </div>
        <Space wrap>

          {editable && (
            <Button
              type="primary"
              onClick={() => {
                setMethod("source");
                setSubmitting(true);
              }}
            >
              提报出勤
            </Button>
          )}
        </Space>
      </div>
      <MonthTabs
        value={activeTab}
        onChange={(value) => { setTab(value); setMonthQuery({tab: value}); }}
        items={tabs}
        label="月表内容"
      />
      {activeTab === "effective" &&
        capabilities.can_read &&
        (record ? (
          <MonthEffectiveTable
            monthId={record.id}
            ownerName={ownerName}
            month={month}
            writable={editable}
            changed={created}
          />
        ) : (
          <div className="attendance-month-empty">
            <strong>暂无有效出勤</strong>
          </div>
        ))}
      {activeTab === "history" &&
        (record ? (
          <MonthHistory monthId={record.id} navigate={navigate} />
        ) : (
          <div className="attendance-month-empty">本月尚无提交历史</div>
        ))}
      {activeTab === "owner-summary" && capabilities.can_read && (
        <MonthSummary month={month} ownerId={ownerId} />
      )}
      {editable && submitting && (
        <Modal
          title="提报出勤"
          open
          footer={null}
          width={1100}
          className="attendance-month-dialog"
          destroyOnHidden
          closable={!submitPending}
          keyboard={!submitPending}
          mask={{ closable: false }}
          onCancel={() => setSubmitting(false)}
        >
          <div className="attendance-month submission-form">
            <p className="attendance-submission-context">
              <strong>{ownerName}</strong>
              <span>{month} 出勤</span>
            </p>
            {method === "source" && (
              <Steps
                size="small"
                current={0}
                items={[
                  { title: "填写来源" },
                  { title: "校验与变更预览" },
                  { title: "确认提交" },
                ]}
              />
            )}
            <Radio.Group
              disabled={submitPending}
              className="attendance-method"
              aria-label="提报方式"
              value={method}
              onChange={(event) => setMethod(event.target.value)}
              options={[
                { value: "source", label: "从飞书表格导入" },
                { value: "fill", label: "手工填报" },
              ]}
            />
            {method === "source" ? (
              <MonthSource
                ownerId={ownerId}
                month={month}
                onCreated={created}
                onDenied={state.deny}
                onPendingChange={setSubmitPending}
              />
            ) : (
              <MonthRosterFill
                ownerId={ownerId}
                month={month}
                onCreated={created}
                onDenied={state.deny}
                onPendingChange={setSubmitPending}
              />
            )}
          </div>
        </Modal>
      )}
    </>
  );
}

export function AttendanceMonthWorkspace({
  capabilities,
  navigate,
  onLegacy,
}: {
  capabilities: Schema["AttendanceMonthCapabilities"];
  navigate: (path: string) => void;
  onLegacy?: () => void;
}) {
  const canOpenMonth = capabilities.can_read || capabilities.can_submit;
  const root = useRef<HTMLDivElement>(null);
  useStickyStack(root, monthLayers);
  const [month, setMonth] = useState(monthQuery("month") || capabilities.selectable_months[0] || "");
  const [chosenOwner, setChosenOwner] = useState<number | undefined>(monthQueryId("owner") || capabilities.default_owner_pm_id || undefined);
  const [section, setSection] = useState("month");
  const management = [
    ...(capabilities.can_view_summary
      ? [{ key: "global-summary", label: "全量人员月度汇总" }]
      : []),
    ...(capabilities.can_reconcile_duplicates
      ? [{ key: "duplicates", label: "疑似重复核对" }]
      : []),
    ...(capabilities.can_manage_scope
      ? [{ key: "scope", label: "责任范围配置" }]
      : []),
  ];
  const available = [
    ...(canOpenMonth ? [{ key: "month", label: "月度出勤" }] : []),
    ...management,
  ];
  const active = available.find((item) => item.key === section) || available[0];
  const owners = useResource(
    useCallback(
      (signal: AbortSignal) =>
        canOpenMonth
          ? monthApi.owners(month, signal).then((data) => ({...data, month}))
          : Promise.resolve({ items: [], total: 0, month }),
      [month, canOpenMonth],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const ownerId = owners.data?.month === month && owners.data?.items.some((item) => item.id === chosenOwner)
    ? chosenOwner
    : undefined;
  const ownerName =
    owners.data?.items.find((item) => item.id === ownerId)?.name || "";
  return (
    <Card ref={root} className="oa-work-card attendance-month" variant="borderless">
      <DetailPageHeader
        headingLevel={2}
        title={active?.key === "month" ? "PM 月度出勤" : active?.label ?? "月度出勤"}
        back={canOpenMonth && active?.key !== "month"
          ? { label: "返回月度出勤", onClick: () => setSection("month") }
          : undefined}
        actions={
          (management.length > 0 || (onLegacy && capabilities.can_read)) && (
            <Dropdown
              trigger={["click"]}
              menu={{
                items: [
                  ...management,
                  ...(onLegacy && capabilities.can_read
                    ? [{ key: "legacy", label: "旧版提报记录（只读）" }]
                    : []),
                ],
                selectedKeys: [active?.key || ""],
                onClick: ({ key }) =>
                  key === "legacy" ? onLegacy?.() : setSection(key),
              }}
            >
              <Button>
                出勤管理 <DownOutlined aria-hidden="true" />
              </Button>
            </Dropdown>
          )
        }
      />
      {!capabilities.ready && (
        <Alert
          type="warning"
          title={
            capabilities.readiness_message ||
            "请先完成迁移预检，处理归属、冲突及在途审批。"
          }
        />
      )}
      {active?.key !== "scope" && (
        <div className="attendance-month-selectors">
          <label>
            出勤月份
            <input
              className="attendance-select"
              aria-label="出勤月份"
              type="month"
              value={month}
              onChange={(event) => {
                if (event.target.value) {
                  setMonth(event.target.value);
                  setMonthQuery({month: event.target.value});
                  clearMonthDetailFilters();
                }
              }}
            />
          </label>
          {canOpenMonth && active?.key === "month" && (
            <label>
              归属 PM
              {owners.data?.items.length === 1 && ownerId === capabilities.default_owner_pm_id ? <span>{ownerName}</span> : <Select
                id="attendance-month-owner"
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
                onChange={(value) => { setChosenOwner(value); setMonthQuery({owner: value}); clearMonthDetailFilters(); }}
              />}
            </label>
          )}

        </div>
      )}
      {canOpenMonth &&
        active?.key === "month" &&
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
            title={owners.data.items.length ? "请选择归属 PM" : "暂无可用 PM"}
            action={
              <Button size="small" onClick={owners.reload}>
                刷新归属列表
              </Button>
            }
          />
        ))}
      {active?.key === "global-summary" && capabilities.can_view_summary && (
        <MonthSummary key={month} month={month} />
      )}
      {active?.key === "duplicates" &&
        capabilities.can_reconcile_duplicates && (
          <MonthDuplicates
            key={month}
            month={month}
            writable={capabilities.ready}
          />
        )}
      {active?.key === "scope" && capabilities.can_manage_scope && (
        <MonthScopeConfiguration writable={capabilities.ready} />
      )}
    </Card>
  );
}
