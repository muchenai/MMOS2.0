import {
  clearMonthDetailFilters,
  monthQuery,
  monthQueryId,
  parsePositiveMonthId,
  resolveAttendanceSnapshot,
  setMonthQuery,
  syncAttendanceStoreFromUrl,
  validAttendanceMonth,
} from "./navigation";
import { useCallback, useContext, useEffect, useRef, useState } from "react";
import { PilotNavigationContext } from "../../shared/navigation/pilotNavigation";
import {
  Alert,
  App,
  Button,
  Card,
  Modal,
  Radio,
  Segmented,
  Select,
  Space,
  Tooltip,
} from "antd";
import dayjs from "dayjs";
import { DatePicker, DetailPageHeader, useStickyStack } from "@mmos/ui";
import { ApiError, type Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { displayValue } from "./presentation";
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
  submitting,
  closeSubmit,
}: {
  ownerId: number;
  ownerName: string;
  month: string;
  capabilities: Schema["AttendanceMonthCapabilities"];
  navigate: (path: string) => void;
  /** Opened by the page header's single 提报出勤 entry. */
  submitting: boolean;
  closeSubmit: () => void;
}) {
  const store = useContext(PilotNavigationContext)?.store ?? null;
  const [initialSnapshot] = useState(() => resolveAttendanceSnapshot(store));
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => monthApi.months(ownerId, month, 0, signal),
      [ownerId, month],
    ),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );
  useAttendanceClockRefresh(state.reload);
  const defaultTab = capabilities.can_read ? "effective" : "history";
  const [tab, setTab] = useState(
    () => initialSnapshot.params.tab || defaultTab,
  );
  const [method, setMethod] = useState("source");
  const [submitPending, setSubmitPending] = useState(false);
  const { message } = App.useApp();
  const denySubmission = (error: Error) => {
    // The permission refresh unmounts the dialog, including its inline error.
    if (error instanceof ApiError && error.status === 403) {
      void message.error(method === "source"
        ? "无权为所选 PM 提报本月完整出勤表，请核对提报范围。"
        : "无权提报所选对象的出勤，请核对提报范围。", 6);
    }
    closeSubmit();
    state.deny(error);
  };
  const editable =
    capabilities.can_submit &&
    capabilities.selectable_months.includes(month);
  useEffect(() => {
    setMonthQuery({ owner: ownerId, month }, store);
  }, [ownerId, month, store]);
  useEffect(() => {
    const onPopState = () => {
      setTab(monthQuery("tab") || defaultTab);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [defaultTab]);
  const created = (id: number) => navigate(`/attendance/month-changes/${id}${window.location.search}`);
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  const record = state.data.items[0];
  const tabs = [
    ...(capabilities.can_read ? [{ key: "effective", label: "当月明细" }] : []),
    { key: "history", label: "提报记录" },
    ...(capabilities.can_read
      ? [{ key: "owner-summary", label: "本 PM 人员汇总" }]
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
                : "可查看提报记录并提报出勤"}
            </span>
          )}
        </div>
      </div>
      <MonthTabs
        value={activeTab}
        onChange={(value) => { setTab(value); setMonthQuery({tab: value}, store); }}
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
      {activeTab === "history" && (record ? (
        <MonthHistory monthId={record.id} navigate={navigate} />
      ) : (
        <div className="attendance-month-empty">本月尚无提报记录</div>
      ))}
      {activeTab === "owner-summary" && capabilities.can_read && (
        <MonthSummary month={month} ownerId={ownerId} />
      )}
      {editable && submitting && (
        <Modal
          title="提报出勤"
          open
          footer={null}
          width={1200}
          style={{ maxWidth: "calc(100vw - 32px)" }}
          className="attendance-month-dialog"
          destroyOnHidden
          closable={!submitPending}
          keyboard={!submitPending}
          mask={{ closable: false }}
          onCancel={closeSubmit}
        >
          <div className="attendance-month submission-form">
            <p className="attendance-submission-context">
              <strong>{ownerName}</strong>
              <span>{month} 出勤</span>
            </p>
            <Radio.Group
              disabled={submitPending}
              className="attendance-method"
              aria-label="提报方式"
              value={method}
              onChange={(event) => setMethod(event.target.value)}
              options={[
                { value: "source", label: "飞书表格导入" },
                { value: "fill", label: "手工填报" },
              ]}
            />
            <p className="attendance-month-note">
              {method === "source"
                ? "读取后进入核对页，确认后生效。"
                : "提交后进入核对页，确认后生效。"}
            </p>
            {method === "source" ? (
              <MonthSource
                ownerId={ownerId}
                month={month}
                headers={capabilities.template_headers}
                onCreated={created}
                onDenied={denySubmission}
                onPendingChange={setSubmitPending}
              />
            ) : (
              <MonthRosterFill
                ownerId={ownerId}
                month={month}
                onCreated={created}
                onDenied={denySubmission}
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
}: {
  capabilities: Schema["AttendanceMonthCapabilities"];
  navigate: (path: string) => void;
}) {
  const store = useContext(PilotNavigationContext)?.store ?? null;
  const canOpenMonth = capabilities.can_read || capabilities.can_submit;
  const root = useRef<HTMLDivElement>(null);
  useStickyStack(root, monthLayers);
  const [initialSnapshot] = useState(() => resolveAttendanceSnapshot(store));
  const [month, setMonth] = useState(
    () => validAttendanceMonth(initialSnapshot.params.month) || capabilities.selectable_months[0] || "",
  );
  const [linkedProject, setLinkedProject] = useState(() =>
    initialSnapshot.params.target_type === "PROJECT"
      ? parsePositiveMonthId(initialSnapshot.params.target_id)
      : undefined,
  );
  const [chosenOwner, setChosenOwner] = useState<number | undefined>(() => {
    const initialLinked =
      initialSnapshot.params.target_type === "PROJECT"
        ? parsePositiveMonthId(initialSnapshot.params.target_id)
        : undefined;
    return (
      parsePositiveMonthId(initialSnapshot.params.owner) ??
      (initialLinked ? undefined : capabilities.default_owner_pm_id ?? undefined)
    );
  });
  // The view lives in the URL so a refresh or a shared link reopens it.
  const [section, setSection] = useState(() => initialSnapshot.params.view || "month");
  const [submitting, setSubmitting] = useState(false);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    if (!store) return;
    if (initialSnapshot.explicit) {
      syncAttendanceStoreFromUrl(store);
    } else if (Object.keys(initialSnapshot.params).length > 0) {
      setMonthQuery(initialSnapshot.params, store);
    }
  }, [initialSnapshot, store]);

  useEffect(() => {
    const onPopState = () => {
      const nextMonth = validAttendanceMonth(monthQuery("month")) || capabilities.selectable_months[0] || "";
      const nextLinked = monthQuery("target_type") === "PROJECT" ? monthQueryId("target_id") : undefined;
      const nextOwner = monthQueryId("owner") ?? (nextLinked ? undefined : capabilities.default_owner_pm_id ?? undefined);
      setMonth(nextMonth);
      setLinkedProject(nextLinked);
      setChosenOwner(nextOwner);
      setSection(monthQuery("view") || "month");
      syncAttendanceStoreFromUrl(store);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [capabilities.default_owner_pm_id, capabilities.selectable_months, store]);
  const available = [
    ...(canOpenMonth ? [{ key: "month", label: "PM 月度出勤" }] : []),
    ...(capabilities.can_view_summary
      ? [{ key: "global-summary", label: "全量人员汇总" }]
      : []),
    ...(capabilities.can_reconcile_duplicates
      ? [{ key: "duplicates", label: "疑似重复核对" }]
      : []),
    ...(capabilities.can_manage_scope
      ? [{ key: "scope", label: "责任范围配置" }]
      : []),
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
  const allowedOwners = owners.data?.month === month ? owners.data.items : [];
  const owner = linkedProject && chosenOwner === undefined && allowedOwners.length === 1
    ? allowedOwners[0]
    : allowedOwners.find((item) => item.id === chosenOwner);
  const ownerId = owner?.id;
  const ownerName = owner?.name ?? "";
  const onMonthView = active?.key === "month";
  const blocked = !capabilities.selectable_months.includes(month)
    ? `该月份不可提报（可提报：${capabilities.selectable_months.join("、") || "无"}）`
    : !ownerId ? "请先选择归属 PM" : "";
  const refresh = () => {
    setRevision((current) => current + 1);
    owners.reload();
  };
  return (
    <Card ref={root} className="oa-work-card attendance-month" variant="borderless">
      <DetailPageHeader
        headingLevel={2}
        title={active?.label ?? "PM 月度出勤"}
        actions={
          <Space wrap>
            <Button onClick={refresh}>刷新</Button>
            {onMonthView &&
              capabilities.can_submit &&
              (blocked ? (
                // React never sends hover events to a disabled button, so the reason hangs on a focusable wrapper.
                <Tooltip title={blocked} trigger={["hover", "focus"]}>
                  <span className="attendance-disabled-action" tabIndex={0}>
                    <Button type="primary" disabled>
                      提报出勤
                    </Button>
                  </span>
                </Tooltip>
              ) : (
                <Button type="primary" onClick={() => setSubmitting(true)}>
                  提报出勤
                </Button>
              ))}
          </Space>
        }
      />
      {onMonthView && (
        <p className="attendance-month-cutoff">
          截止次月 3 日 23:59:59（上海时间），逾期需 HR 审核。
        </p>
      )}
      {available.length > 1 && (
        <Segmented
          className="attendance-month-views"
          aria-label="出勤视图"
          value={active?.key}
          options={available.map((item) => ({
            value: item.key,
            label: item.label,
          }))}
          onChange={(value) => {
            const key = String(value);
            setSection(key);
            setSubmitting(false);
            setMonthQuery({ view: key === "month" ? undefined : key }, store);
          }}
        />
      )}
      {active?.key !== "scope" && (
        <div className="attendance-month-selectors">
          <label>
            出勤月份
            <DatePicker
              aria-label="出勤月份"
              picker="month"
              format="YYYY-MM"
              allowClear={false}
              value={month ? dayjs(month) : null}
              onChange={(value) => {
                if (!value) return;
                const next = value.format("YYYY-MM");
                setMonth(next);
                setMonthQuery({ month: next }, store);
                setLinkedProject(undefined);
                clearMonthDetailFilters(store);
                store?.remove("attendance.summary.page");
                store?.remove("attendance.duplicates.page");
              }}
            />
          </label>
          {canOpenMonth && onMonthView && (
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
                onChange={(value) => {
                  if (ownerId !== undefined) {
                    if (linkedProject && monthQuery("target_type") === "PROJECT" && monthQueryId("target_id") === linkedProject) {
                      setMonthQuery({ search: undefined, page: undefined, history_page: undefined }, store);
                    } else {
                      setLinkedProject(undefined);
                      clearMonthDetailFilters(store);
                    }
                  }
                  setChosenOwner(value);
                  setMonthQuery({ owner: value }, store);
                }}
              />}
            </label>
          )}

        </div>
      )}
      {canOpenMonth &&
        onMonthView &&
        (!owners.data ? (
          <ResourceState error={owners.error} reload={owners.reload} />
        ) : ownerId ? (
          <SelectedMonth
            key={`${ownerId}:${month}:${revision}`}
            ownerId={ownerId}
            ownerName={ownerName}
            month={month}
            capabilities={capabilities}
            navigate={navigate}
            submitting={submitting}
            closeSubmit={() => setSubmitting(false)}
          />
        ) : (
          <Alert
            type="info"
            title={owners.data.items.length ? "请选择归属 PM" : "暂无可用 PM"}
          />
        ))}
      {active?.key === "global-summary" && capabilities.can_view_summary && (
        <MonthSummary key={`${month}:${revision}`} month={month} />
      )}
      {active?.key === "duplicates" &&
        capabilities.can_reconcile_duplicates && (
          <MonthDuplicates key={`${month}:${revision}`} month={month} />
        )}
      {active?.key === "scope" && capabilities.can_manage_scope && (
        <MonthScopeConfiguration key={revision} />
      )}
    </Card>
  );
}
