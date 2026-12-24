import { useCallback, useEffect, useState } from "react";
import dayjs from "dayjs";
import { Button, Select, Space, Table, Tabs, Tooltip, Typography } from "antd";
import { BusinessAudit } from "./BusinessAudit";
import { DateRangePicker, EntityListPage, FilterPanel, PageState, ValueTag } from "@mmos/ui";
import type { components } from "@mmos/api-client";
import { erpApi } from "../../shared/api/client";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { useClampPage, usePersistedState } from "../../shared/navigation/usePersistedState";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { SECURITY_ACTION_LABELS } from "./securityActions";

type Event = components["schemas"]["SecurityEvent"];

const CLI_SUCCESS_ACTIONS = new Set(["cli_plan_created", "cli_plan_confirmed", "cli_command"]);
const CLIENT_SOURCE_LABELS: Record<string, string> = {
  web: "网页端",
  cli: "命令行",
};

type AuditFilters = {
  actor: string;
  action: string;
  outcome: string;
  dateFrom: string;
  dateTo: string;
};

const INITIAL_FILTERS: AuditFilters = {
  actor: "",
  action: "",
  outcome: "",
  dateFrom: "",
  dateTo: "",
};

function normalizeAuditPage(raw: unknown, fallback: number): number {
  return typeof raw === "number" && Number.isSafeInteger(raw) && raw > 0 ? raw : fallback;
}

function normalizeAuditFilters(raw: unknown, fallback: AuditFilters): AuditFilters {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Record<string, unknown>;
  return {
    actor: typeof candidate.actor === "string" ? candidate.actor : "",
    action: typeof candidate.action === "string" ? candidate.action : "",
    outcome: typeof candidate.outcome === "string" ? candidate.outcome : "",
    dateFrom: typeof candidate.dateFrom === "string" ? candidate.dateFrom : "",
    dateTo: typeof candidate.dateTo === "string" ? candidate.dateTo : "",
  };
}

function OutcomeTag({ action, outcome }: { action: string; outcome: string }) {
  if (action === "login_failed") {
    return <ValueTag label="未完成" tone="error" detail={outcome ? `原始值：${outcome}` : undefined} />;
  }
  if (CLI_SUCCESS_ACTIONS.has(action)) {
    return <ValueTag label="成功" tone="success" detail={outcome ? `原始值：${outcome}` : undefined} />;
  }
  return <EnumTag domain="auditOutcome" value={outcome} />;
}

function RequestIdCell({ value }: { value: string | null | undefined }) {
  const text = value?.trim();
  if (!text) return <Typography.Text type="secondary">—</Typography.Text>;
  return (
    <Space size={4} style={{ maxWidth: "100%" }}>
      <Tooltip title={text}>
        <span
          className="erp-code-value"
          style={{
            display: "inline-block",
            maxWidth: 180,
            overflow: "hidden",
            textOverflow: "ellipsis",
            whiteSpace: "nowrap",
            verticalAlign: "middle",
          }}
        >
          {text}
        </span>
      </Tooltip>
      <Typography.Text
        copyable={{ text, tooltips: ["复制追踪编号", "已复制"] }}
        aria-label={`复制追踪编号 ${text}`}
      />
    </Space>
  );
}

export function SecurityEventsPage() {
  return <Tabs defaultActiveKey="security" destroyOnHidden items={[
    {key:"security",label:"安全与登录审计",children:<SecurityEvents/>},
    {key:"business",label:"业务操作与代操作审计",children:<BusinessAudit source="AUDIT"/>},
    {key:"cli",label:"CLI 委托执行追踪",children:<BusinessAudit source="CLI"/>},
  ]}/>;
}

function SecurityEvents() {
  const [items, setItems] = useState<Event[]>([]);
  const [page, setPage] = usePersistedState<number>("system.audit.page", 1, { normalize: normalizeAuditPage });
  const [filters, setFilters, resetFilters] = usePersistedState<AuditFilters>(
    "system.audit.filters",
    INITIAL_FILTERS,
    { normalize: normalizeAuditFilters },
  );
  const [total, setTotal] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [state, setState] = useState<
    "ready" | "loading" | "error" | "forbidden"
  >("loading");
  const [retry, setRetry] = useState(0);
  const reload = useCallback(() => setRetry((value) => value + 1), []);
  const updateFilters = useCallback(
    (patch: Partial<AuditFilters>) => {
      setFilters((prev) => ({ ...prev, ...patch }));
      setPage(1);
    },
    [setFilters, setPage],
  );
  const hasFilters = Boolean(
    filters.actor || filters.action || filters.outcome || filters.dateFrom || filters.dateTo,
  );
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      setState("loading");
      try {
        const query: {
          page: number;
          actor?: string;
          action?: string;
          outcome?: string;
          date_from?: string;
          date_to?: string;
        } = { page };
        if (filters.actor.trim()) query.actor = filters.actor.trim();
        if (filters.action) query.action = filters.action;
        if (filters.outcome) query.outcome = filters.outcome;
        if (filters.dateFrom) query.date_from = filters.dateFrom;
        if (filters.dateTo) query.date_to = filters.dateTo;
        const { data, response } = await erpApi.GET(
          "/api/v1/audit/security-events",
          {
            params: { query },
            signal: controller.signal,
          },
        );
        if (controller.signal.aborted) return;
        if (response.status === 403) {
          setItems([]);
          setTotal(0);
          setLoaded(false);
          setState("forbidden");
          return;
        }
        if (!response.ok || !data) throw new Error("load");
        setItems(data.items);
        setTotal(data.total);
        setLoaded(true);
        setState("ready");
      } catch {
        if (!controller.signal.aborted) setState("error");
      }
    }
    void load();
    return () => controller.abort();
  }, [page, filters, retry]);
  useClampPage(loaded ? total : undefined, page, 20, setPage, loaded && state === "ready");
  const showTable = loaded && (state === "ready" || state === "loading");
  return (
    <EntityListPage
      title="安全审计"
      description="登录与授权操作记录，仅展示权限范围内的事件。"
      actions={
        <Button onClick={reload} loading={state === "loading"}>
          刷新
        </Button>
      }
      filters={
        state !== "forbidden" ? (
          <FilterPanel
            onClear={
              hasFilters
                ? () => {
                    resetFilters();
                    setPage(1);
                  }
                : undefined
            }
          >
            <ControlledSearchInput
              aria-label="搜索操作人"
              placeholder="搜索操作人姓名、工号或账号"
              value={filters.actor}
              submitOnEmptyChange
              onSearch={(value) => updateFilters({ actor: value })}
              style={{ width: 290, maxWidth: "100%" }}
            />
            <Select<string>
              aria-label="筛选操作类型"
              placeholder="全部操作类型"
              allowClear
              showSearch={{ optionFilterProp: "label" }}
              style={{ width: 200 }}
              value={filters.action || undefined}
              onChange={(value) => updateFilters({ action: value ?? "" })}
              options={Object.entries(SECURITY_ACTION_LABELS).map(([value, label]) => ({
                value,
                label,
              }))}
            />
            <Select<string>
              aria-label="筛选操作结果"
              placeholder="全部结果"
              allowClear
              style={{ width: 150 }}
              value={filters.outcome || undefined}
              onChange={(value) => updateFilters({ outcome: value ?? "" })}
              options={[
                { value: "success", label: "成功" },
                { value: "failure", label: "失败 / 未完成" },
              ]}
            />
            <DateRangePicker
              aria-label="筛选时间范围"
              placeholder={["开始日期", "结束日期"]}
              value={[
                filters.dateFrom ? dayjs(filters.dateFrom) : null,
                filters.dateTo ? dayjs(filters.dateTo) : null,
              ]}
              onChange={(dates) =>
                updateFilters({
                  dateFrom: dates?.[0]?.format("YYYY-MM-DD") ?? "",
                  dateTo: dates?.[1]?.format("YYYY-MM-DD") ?? "",
                })
              }
            />
          </FilterPanel>
        ) : undefined
      }
    >
      {!showTable ? (
        <PageState
          state={state === "ready" ? "loading" : state}
          action={
            state === "error" ? (
              <Button onClick={reload}>重试</Button>
            ) : undefined
          }
        />
      ) : (
        <Table<Event>
          sticky
          rowKey="id"
          loading={state === "loading"}
          dataSource={items}
          scroll={{ x: 920 }}
          pagination={{
            current: page,
            pageSize: 20,
            total,
            onChange: setPage,
            showSizeChanger: false,
            showTotal: (count) => `共 ${count} 条`,
          }}
          columns={[
            {
              title: "时间",
              dataIndex: "created_at",
              width: 160,
              render: formatDateTime,
            },
            {
              title: "操作人",
              dataIndex: "actor_name",
              width: 140,
              render: (value: string | undefined) => value || "姓名未维护",
            },
            {
              title: "目标用户",
              dataIndex: "target_user_name",
              width: 140,
              render: (value: string | undefined) => value || "—",
            },
            {
              title: "操作",
              dataIndex: "action",
              width: 180,
              render: (value: string) => SECURITY_ACTION_LABELS[value] ?? value,
            },
            {
              title: "结果",
              dataIndex: "outcome",
              width: 120,
              render: (value: string, row: Event) => (
                <OutcomeTag action={row.action} outcome={value} />
              ),
            },
            { title:"客户端", dataIndex:"client_source", width:100, render:(v: string | null | undefined)=>v ? (CLIENT_SOURCE_LABELS[v.toLowerCase()] ?? v) : "—" },
            { title:"命令", dataIndex:"command_id", width:180, render:v=>v || "—" },
            { title:"授权标识", dataIndex:"grant_id", width:220, render:(v:string|null)=><RequestIdCell value={v}/> },
            {
              title: "追踪编号",
              dataIndex: "request_id",
              width: 240,
              render: (value: string | null | undefined) => <RequestIdCell value={value} />,
            },
          ]}
        />
      )}
    </EntityListPage>
  );
}
