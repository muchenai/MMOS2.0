import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Input, Modal, Select, Space, Table, Tag } from "antd";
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
import { ProjectFilterSelect } from "./ProjectFilterSelect";
import { hasMultipleTrialValues, loadTrialList, selectedTrialValues, trialFilterText } from "./trialListFilters";
import { quotationApi } from "../quotations/api";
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
function readTrialList(): { page: number; status?: TrialStatus; filters: Record<string,string> } {
  try { return JSON.parse(sessionStorage.getItem("trial-list-filters") ?? "null") ?? { page: 1, filters: {} }; }
  catch { return { page: 1, filters: {} }; }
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
    if (result?.result !== "SUCCESS" || !quotationAccess.current) return;
    const controller = new AbortController();
    quotationCheck.current = controller;
    // Operation permission alone does not guarantee access to this project's quotation.
    void quotationApi.context(result.project_id, controller.signal).then(() => {
      if (!controller.signal.aborted) navigate(`/quotations/${result.project_id}`);
    }, () => {
      if (!controller.signal.aborted)
        setQuotationNotice("试标已通过，报价页面暂时无法访问，可稍后从报价管理进入。");
    });
  };
  return { quotationNotice, afterResult };
}

export function TrialsList({ navigate, canViewQuotation = false }: { navigate: (path: string) => void; canViewQuotation?: boolean }) {
  const [page, setPage] = useState(() => readTrialList().page);
  const [filters, setFilters] = useState<Record<string, string>>(() => readTrialList().filters);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [filterOpen, setFilterOpen] = useState(false);
  const applyFilters = (next: Record<string, string>) => { setFilters(next); setPage(1); };
  const updateDraft = (key: string, value?: string | null) =>
    setDraft(previous => ({ ...previous, [key]: value ?? "" }));

  const [status, setStatus] = useState<TrialStatus | undefined>(() => readTrialList().status);
  useEffect(() => { sessionStorage.setItem("trial-list-filters", JSON.stringify({ page, status, filters })); }, [page, status, filters]);
  const [mutationTrialId, setMutationTrialId] = useState<number | null>(null);
  const { quotationNotice, afterResult: openQuotation } = useTrialQuotationResult(canViewQuotation, navigate);
  const changeStatus = (value: TrialStatus | undefined) => {
    setStatus(value);
    setPage(1);
  };
  const multiSelect = hasMultipleTrialValues(filters);
  const offset = multiSelect ? 0 : (page - 1) * 20;
  const loader = useCallback(
    (signal: AbortSignal) =>
      loadTrialList({ offset, limit: 20, ...(status ? { status } : {}), ...filters }, signal),
    [offset, status, filters],
  );
  const state = useResource(loader, { refreshOnPermissionsChanged: true });
  // Requests belong to the page: filtering may unmount the initiating row.
  const mutation = useMutation((error) => {
    state.deny(error);

  });
  const afterResult = (result?: Schema["TrialOut"]) => {
    state.reload();

    openQuotation(result);
  };

  return (
    <CommercialListPage label="试标管理"
      toolbar={<>
        <Input.Search key={filters.search ?? ""} defaultValue={filters.search} aria-label="搜索试标" placeholder="项目编号或名称" allowClear onSearch={value => applyFilters({ ...filters, search: value.trim() })} />
        <Button aria-haspopup="dialog" aria-expanded={filterOpen} onClick={() => { setDraft(filters); setFilterOpen(true); }}>筛选</Button>
        {Object.entries(filters).filter(([, value]) => value).map(([key, value]) => <Tag key={key} closable onClose={() => { const next = { ...filters }; delete next[key]; applyFilters(next); }}>{({ search: "搜索", customer_id: "客户", pm_id: "项目经理", project_status: "项目状态", started_from: "开始日期起", started_to: "开始日期止", updated_from: "更新日期起", updated_to: "更新日期止" } as Record<string,string>)[key]}{trialFilterText(key, value)}</Tag>)}
        {(status || Object.values(filters).some(Boolean)) && <Button onClick={() => { applyFilters({}); changeStatus(undefined); }}>清除条件</Button>}
      </>}
      tabs={{ activeKey: status ?? "ALL", onChange: value => changeStatus(value === "ALL" ? undefined : value as TrialStatus), items: [{ key: "ALL", label: "全部" }, ...trialStatuses.map(value => ({ key: value, label: enumLabel("trial", value) }))] }}
    >
      <Modal title="试标筛选" centered width={720} className="project-filter-dialog" open={filterOpen}
        onCancel={() => setFilterOpen(false)} cancelText="取消" okText="应用筛选"
        onOk={() => {
          applyFilters(Object.fromEntries(Object.entries(draft).filter(([, value]) => value)));
          setFilterOpen(false);
        }}
        footer={(_, { CancelBtn, OkBtn }) => (
          <div className="trial-filter-footer">
            <Button onClick={() => setDraft({})}>重置</Button>
            <Space><CancelBtn /><OkBtn /></Space>
          </div>
        )}
      >
        <div className="project-filter-form">
          <div className="project-filter-grid">
            <div className="project-filter-field">
              <span>客户</span>
              <ProjectFilterSelect kind="customer" label="客户" value={selectedTrialValues(draft.customer_id)}
                onChange={values => updateDraft("customer_id", values?.join(","))} />
            </div>
            <div className="project-filter-field">
              <span>项目经理</span>
              <ProjectFilterSelect kind="pm" label="项目经理" value={selectedTrialValues(draft.pm_id)}
                onChange={values => updateDraft("pm_id", values?.join(","))} />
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
          locale={{ emptyText: status ? "没有符合条件的试标" : "暂无试标" }}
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
              width: 220,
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
        <Space wrap>
          {trial.status !== "FAILED" && trial.status !== "RETROSPECTIVE" && trial.result !== "FAILURE" && (
            <RecruitmentEntry source="TRIAL" projectId={trial.project_id} trialId={trial.trial_id} />
          )}
          <TrialActions trial={trial} onChanged={result => { state.reload(); afterResult(result); }} mutation={mutation} />
        </Space>
      }
    >
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      {quotationNotice && <Alert type="info" showIcon title={quotationNotice} />}
      <TrialOverview trial={trial} />
    </ObjectDetailPage></div>
  );
}
import { clickableRow } from "@mmos/ui";
