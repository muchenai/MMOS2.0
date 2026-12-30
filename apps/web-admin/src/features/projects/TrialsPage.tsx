import { ApprovalHistory } from "../todos/ApprovalProgress";
import { OperationTimeline } from "../audit/BusinessAudit";
import { useCallback, useContext, useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Modal, Select, Space, Table, Tag } from "antd";
import { CommercialListPage, DateInput, ObjectDetailPage, ProjectNameCell } from "@mmos/ui";
import { FileTextOutlined } from "@ant-design/icons";
import { api, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { enumLabel } from "../../shared/presentation/enumPresentation";
import { CodeValue } from "../../shared/presentation/DataValue";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { TrialOverview } from "./TrialOverview";
import { RecruitmentEntry } from "../recruitment/RecruitmentEntry";
import { TrialActions } from "./TrialActions";
import { TrialResourceActions } from "./TrialResourceActions";
import { ProjectFilterSelect, type ProjectFilterOption } from "./ProjectFilterSelect";
import { hasMultipleTrialValues, loadTrialList, selectedTrialValues, trialFilterText } from "./trialListFilters";
import { quotationApi } from "../quotations/api";
import { PilotNavigationContext } from "../../shared/navigation/pilotNavigation";
import { readLegacySessionKey } from "../../shared/navigation/pageStateStore";
import { useClampPage, usePersistedState } from "../../shared/navigation/usePersistedState";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import "./project-list.css";

type TrialListItem = Schema["TrialListItem"];
type TrialStatus = Schema["TrialStatus"];
const trialStatuses: TrialStatus[] = ["IN_PROGRESS", "RETROSPECTIVE", "SUCCEEDED", "FAILED"];
const projectStatuses: Schema["ProjectStatus"][] = [
  "TRIAL", "RETROSPECTIVE", "ENDED", "WAITING_QUOTE", "QUOTING",
  "WAITING_START", "OPERATING", "PAUSED", "STAGE_DELIVERED", "FINAL_DELIVERED",
  "CLOSED",
];

const shownDate = formatDateTime;

type TrialFilterOptionKey = "customer_id" | "pm_id";
type TrialFilterOptions = Partial<Record<TrialFilterOptionKey, ProjectFilterOption[]>>;
type PersistedTrialListState = {
  page: number;
  status: TrialStatus | undefined;
  filters: Record<string, string>;
  filterOptions: TrialFilterOptions;
};

const DEFAULT_TRIAL_LIST_STATE: PersistedTrialListState = {
  page: 1,
  status: undefined,
  filters: {},
  filterOptions: {},
};

function normalizeTrialListState(
  raw: unknown,
  fallback: PersistedTrialListState,
): PersistedTrialListState {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return fallback;
  const obj = raw as Record<string, unknown>;
  const page = typeof obj.page === "number" && Number.isInteger(obj.page) && obj.page >= 1 ? obj.page : 1;
  const status =
    typeof obj.status === "string" && (trialStatuses as readonly string[]).includes(obj.status)
      ? (obj.status as TrialStatus)
      : undefined;
  const filters: Record<string, string> = {};
  if (obj.filters && typeof obj.filters === "object" && !Array.isArray(obj.filters)) {
    for (const [key, value] of Object.entries(obj.filters as Record<string, unknown>)) {
      if (typeof value !== "string" || !value) continue;
      const current = key === "project_status"
        ? selectedTrialValues(value).filter(item => projectStatuses.some(status => status === item)).join(",")
        : value;
      if (current) filters[key] = current;
    }
  }
  const filterOptions: TrialFilterOptions = {};
  if (obj.filterOptions && typeof obj.filterOptions === "object" && !Array.isArray(obj.filterOptions)) {
    const rawOpts = obj.filterOptions as Record<string, unknown>;
    for (const key of ["customer_id", "pm_id"] as const) {
      const items = rawOpts[key];
      if (Array.isArray(items)) {
        filterOptions[key] = items.filter(
          (item): item is ProjectFilterOption =>
            Boolean(item) &&
            typeof item === "object" &&
            typeof (item as ProjectFilterOption).value === "string" &&
            typeof (item as ProjectFilterOption).label === "string",
        );
      }
    }
  }
  return { page, status, filters, filterOptions };
}

function readLegacyTrialList(): PersistedTrialListState {
  const raw = readLegacySessionKey("trial-list-filters");
  if (!raw) return DEFAULT_TRIAL_LIST_STATE;
  try {
    return normalizeTrialListState(JSON.parse(raw), DEFAULT_TRIAL_LIST_STATE);
  } catch {
    return DEFAULT_TRIAL_LIST_STATE;
  }
}

function useTrialQuotationResult(canViewQuotation: boolean, navigate: (path: string) => void) {
  const [quotationNotice, setQuotationNotice] = useState<string>();
  const quotationCheck = useRef<AbortController | null>(null);
  const quotationAccess = useRef(canViewQuotation);
  useLayoutEffect(() => {
    quotationAccess.current = canViewQuotation;
    return () => { quotationCheck.current?.abort(); };
  }, [canViewQuotation]);
  const afterResult = (result?: Schema["TrialOut"]) => {
    setQuotationNotice(undefined);
    quotationCheck.current?.abort();
    if (result?.result !== "SUCCESS") return;
    if (result.project_status === "WAITING_START" || result.project_status === "OPERATING") return;
    if (!quotationAccess.current) return;
    const controller = new AbortController();
    quotationCheck.current = controller;
    // Operation permission alone does not guarantee access to this project's quotation.
    void quotationApi.context(result.project_id, controller.signal).then(() => {
      if (!controller.signal.aborted) navigate(`/quotations/${result.project_id}`);
    }, () => {
      if (!controller.signal.aborted)
        setQuotationNotice("已登记试标成功，报价页面暂时无法访问，可稍后从报价管理进入。");
    });
  };
  return { quotationNotice, afterResult };
}

export function TrialsList({ navigate, canViewQuotation = false }: { navigate: (path: string) => void; canViewQuotation?: boolean }) {
  const navContext = useContext(PilotNavigationContext);
  const [listState, setListState, resetListState] = usePersistedState<PersistedTrialListState>(
    "trials.list",
    () => (navContext ? DEFAULT_TRIAL_LIST_STATE : readLegacyTrialList()),
    { normalize: normalizeTrialListState },
  );
  const { page, status, filters, filterOptions } = listState;
  const setPage = useCallback(
    (nextPage: number) => setListState((current) => ({ ...current, page: nextPage })),
    [setListState],
  );
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [draftOptions, setDraftOptions] = useState<TrialFilterOptions>({});
  const [filterOpen, setFilterOpen] = useState(false);
  const applyFilters = (next: Record<string, string>, nextOptions?: TrialFilterOptions) => {
    setListState((current) => ({
      ...current,
      page: 1,
      filters: next,
      filterOptions: nextOptions ?? {
        ...(next.customer_id ? { customer_id: current.filterOptions.customer_id } : {}),
        ...(next.pm_id ? { pm_id: current.filterOptions.pm_id } : {}),
      },
    }));
  };
  const updateDraft = (key: string, value?: string | null) =>
    setDraft(previous => ({ ...previous, [key]: value ?? "" }));
  const openFilterModal = () => {
    const modalFilters: Record<string, string> = {};
    for (const [key, value] of Object.entries(filters)) {
      if (key !== "search" && value) modalFilters[key] = value;
    }
    setDraft(modalFilters);
    setDraftOptions(filterOptions);
    setFilterOpen(true);
  };

  const [mutationTrialId, setMutationTrialId] = useState<number | null>(null);
  const { quotationNotice, afterResult: openQuotation } = useTrialQuotationResult(canViewQuotation, navigate);
  const changeStatus = (value: TrialStatus | undefined) => {
    setListState((current) => ({ ...current, status: value, page: 1 }));
  };
  const clearAll = () => {
    resetListState();
    setDraft({});
    setDraftOptions({});
  };
  const multiSelect = hasMultipleTrialValues(filters);
  const offset = multiSelect ? 0 : (page - 1) * 20;
  const loader = useCallback(
    (signal: AbortSignal) =>
      loadTrialList({ offset, limit: 20, ...(status ? { status } : {}), ...filters }, signal),
    [offset, status, filters],
  );
  const state = useResource(loader, { refreshOnPermissionsChanged: true });
  useClampPage(state.data?.count, page, 20, setPage);
  // Requests belong to the page: filtering may unmount the initiating row.
  const mutation = useMutation((error) => {
    state.deny(error);

  });
  const afterResult = (result?: Schema["TrialOut"]) => {
    state.reload();

    openQuotation(result);
  };
  const hasFilters = Boolean(status || Object.values(filters).some(Boolean));

  return (
    <CommercialListPage label="试标管理"
      toolbar={<>
        <ControlledSearchInput
          aria-label="搜索试标"
          placeholder="项目编号或名称"
          value={filters.search ?? ""}
          onSearch={value => {
            const next = { ...filters };
            if (value) next.search = value;
            else delete next.search;
            applyFilters(next);
          }}
        />
        <Button aria-haspopup="dialog" aria-expanded={filterOpen} onClick={openFilterModal}>筛选</Button>
        {Object.entries(filters).filter(([, value]) => value).map(([key, value]) => <Tag key={key} closable onClose={() => { const next = { ...filters }; delete next[key]; applyFilters(next); }}>{({ search: "搜索", customer_id: "客户", pm_id: "项目经理", project_status: "项目状态", started_from: "开始日期起", started_to: "开始日期止", updated_from: "更新日期起", updated_to: "更新日期止" } as Record<string,string>)[key]}{trialFilterText(key, value)}</Tag>)}
        {hasFilters && <Button onClick={clearAll}>清除条件</Button>}
      </>}
      tabs={{ activeKey: status ?? "ALL", onChange: value => changeStatus(value === "ALL" ? undefined : value as TrialStatus), items: [{ key: "ALL", label: "全部" }, ...trialStatuses.map(value => ({ key: value, label: enumLabel("trial", value) }))] }}
    >
      <Modal title="试标筛选" centered width={720} className="project-filter-dialog" open={filterOpen}
        onCancel={() => setFilterOpen(false)} cancelText="取消" okText="应用筛选"
        onOk={() => {
          const nextModal = Object.fromEntries(
            Object.entries(draft).filter(([key, value]) => key !== "search" && Boolean(value)),
          );
          const nextFilters = filters.search ? { ...nextModal, search: filters.search } : nextModal;
          const nextOptions: TrialFilterOptions = {
            ...(nextFilters.customer_id ? { customer_id: draftOptions.customer_id } : {}),
            ...(nextFilters.pm_id ? { pm_id: draftOptions.pm_id } : {}),
          };
          applyFilters(nextFilters, nextOptions);
          setFilterOpen(false);
        }}
        footer={(_, { CancelBtn, OkBtn }) => (
          <div className="trial-filter-footer">
            <Button onClick={() => { setDraft({}); setDraftOptions({}); }}>重置</Button>
            <Space><CancelBtn /><OkBtn /></Space>
          </div>
        )}
      >
        <div className="project-filter-form">
          <div className="project-filter-grid">
            <div className="project-filter-field">
              <span>客户</span>
              <ProjectFilterSelect kind="customer" label="客户" value={selectedTrialValues(draft.customer_id)}
                selectedOptions={draftOptions.customer_id}
                onChange={(values, opts) => { updateDraft("customer_id", values?.join(",")); setDraftOptions((prev) => ({ ...prev, customer_id: opts ?? [] })); }} />
            </div>
            <div className="project-filter-field">
              <span>项目经理</span>
              <ProjectFilterSelect kind="pm" label="项目经理" value={selectedTrialValues(draft.pm_id)}
                selectedOptions={draftOptions.pm_id}
                onChange={(values, opts) => { updateDraft("pm_id", values?.join(",")); setDraftOptions((prev) => ({ ...prev, pm_id: opts ?? [] })); }} />
            </div>
            <div className="project-filter-field">
              <span>项目状态</span>
              <Select aria-label="项目状态" placeholder="全部状态" mode="multiple" maxTagCount="responsive"
                showSearch={{ optionFilterProp: "label" }} allowClear value={selectedTrialValues(draft.project_status)}
                onChange={values => updateDraft("project_status", values.join(","))}
                options={projectStatuses.map(value => ({ value, label: enumLabel("project", value) }))} />
            </div>
          </div>
          <div className="trial-filter-dates">
            {([["开始日期", "started_from", "started_to"], ["更新日期", "updated_from", "updated_to"]] as const).map(([label, from, to]) => (
              <div key={from} className="project-filter-field" role="group" aria-label={label}>
                <span>{label}</span>
                <div className="trial-filter-range">
                  <DateInput aria-label={label + "起"} placeholder="起始日期" value={draft[from]} onChange={value => updateDraft(from, value)} />
                  <span aria-hidden="true">至</span>
                  <DateInput aria-label={label + "止"} placeholder="截止日期" value={draft[to]} onChange={value => updateDraft(to, value)} />
                </div>
              </div>
            ))}
          </div>
        </div>
      </Modal>
      {mutation.error && state.data && <Alert type="error" title={mutation.error.message} />}
      {quotationNotice && <Alert type="info" title={quotationNotice} />}
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table<TrialListItem> sticky
          onRow={(row) => clickableRow(() => navigate(`/trials/${row.project_id}`))}
          size="small"
          rowKey="trial_id"
          dataSource={state.data.items}
          locale={{ emptyText: hasFilters ? "没有符合条件的试标" : "暂无试标" }}
          scroll={{ x: 1260 }}
          pagination={{
            current: page,
            pageSize: 20,
            total: state.data.count,
            showSizeChanger: false,
            onChange: (value) => {
              setPage(value);
              if (!multiSelect) state.reload();
            },
          }}
          columns={[
            { title: "项目编号", width: 220, dataIndex: "project_code", render: (value: string) => <CodeValue value={value} /> },
            {
              title: "项目名称",
              width: 260,
              dataIndex: "project_name",
              render: (value: string, row) => (
                <ProjectNameCell name={value} icon={<FileTextOutlined />} onClick={() => navigate(`/trials/${row.project_id}`)} />
              ),
            },
            {
              title: "试标状态",
              dataIndex: "status",
              render: (value: string) => <EnumTag domain="trial" value={value} />,
            },
            {
              title: "项目状态",
              dataIndex: "project_status",
              render: (value: string) => <EnumTag domain="project" value={value} />,
            },
            { title: "开始时间", width: 160, dataIndex: "started_at", render: shownDate },
            { title: "更新时间", width: 160, dataIndex: "updated_at", render: shownDate },
            {
              title: "操作",
              key: "actions",
              fixed: "right",
              width: 268,
              render: (_, row) => <TrialActions trial={row} mutation={{
                ...mutation,
                error: mutationTrialId === row.trial_id ? mutation.error : undefined,
                run: (work, success) => {
                  setMutationTrialId(row.trial_id);
                  return mutation.run(work, success);
                },
              }} onChanged={afterResult} />,
            },
          ]}
        />
      )}
    </CommercialListPage>
  );
}

export function TrialDetail({
  id,
  navigate,
  canViewQuotation = false,
}: {
  id: number;
  navigate: (path: string) => void;
  canViewQuotation?: boolean;
}) {
  const { quotationNotice, afterResult } = useTrialQuotationResult(canViewQuotation, navigate);
  const state = useResource(
    useCallback((signal: AbortSignal) => api.trial(id, signal), [id]),
    { refreshOnPermissionsChanged: true },
  );
  const mutation = useMutation(state.deny);
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  const trial = state.data;

  return (
    <div className="stage-detail-page"><ObjectDetailPage
      title="试标详情"
      back={{ label: "返回试标列表", onClick: () => navigate("/trials") }}
      status={<EnumTag domain="trial" value={trial.status} />}
      description={[trial.project_code, trial.project_name].filter(Boolean).join(" · ") || undefined}
      actions={
        <Space wrap size={[8, 6]}>
          <TrialActions trial={trial} onChanged={result => { state.reload(); afterResult(result); }} mutation={mutation} />
          <TrialResourceActions key={trial.trial_id} trial={trial} />
          {trial.status !== "FAILED" && trial.status !== "RETROSPECTIVE" && trial.result !== "FAILURE" && (
            <RecruitmentEntry reservePlaceholder source="TRIAL" projectId={trial.project_id} trialId={trial.trial_id} />
          )}
        </Space>
      }
    >
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      {quotationNotice && <Alert type="info" showIcon title={quotationNotice} />}
      {trial.confirmation_round > 0
        ? <ApprovalHistory objectType="project_trial" objectId={trial.trial_id}/>
        : <OperationTimeline objectType="project_trial" objectId={trial.trial_id}/>}
      <TrialOverview trial={trial} />
    </ObjectDetailPage></div>
  );
}
import { clickableRow } from "@mmos/ui";
