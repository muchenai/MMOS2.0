import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Drawer, Form, Input, Select, Space, Table, Tabs, Tag } from "antd";
import { EntityListPage, DateInput, ObjectDetailPage, ProjectNameCell } from "@mmos/ui";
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
import { quotationApi } from "../quotations/api";

type TrialListItem = Schema["TrialListItem"];
type TrialStatus = Schema["TrialStatus"];
const trialStatuses: TrialStatus[] = ["IN_PROGRESS", "RETROSPECTIVE", "SUCCEEDED", "FAILED"];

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

const trialListLayers = [":scope > .commercial-toolbar", ":scope > .erp-table-region > .ant-tabs"];

export function TrialsList({ navigate, canViewQuotation = false }: { navigate: (path: string) => void; canViewQuotation?: boolean }) {
  const [page, setPage] = useState(() => readTrialList().page);
  const [filters, setFilters] = useState<Record<string, string>>(() => readTrialList().filters);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [filterOpen, setFilterOpen] = useState(false);
  const applyFilters = (next: Record<string, string>) => { setFilters(next); setPage(1); };

  const [status, setStatus] = useState<TrialStatus | undefined>(() => readTrialList().status);
  useEffect(() => { sessionStorage.setItem("trial-list-filters", JSON.stringify({ page, status, filters })); }, [page, status, filters]);
  const [mutationTrialId, setMutationTrialId] = useState<number | null>(null);
  const { quotationNotice, afterResult: openQuotation } = useTrialQuotationResult(canViewQuotation, navigate);
  const changeStatus = (value: TrialStatus | undefined) => {
    setStatus(value);
    setPage(1);
  };
  const loader = useCallback(
    (signal: AbortSignal) =>
      api.trials({ offset: (page - 1) * 20, limit: 20, ...(status ? { status } : {}), ...filters }, signal),
    [page, status, filters],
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
    <EntityListPage variant="commercial" title="试标管理" stickyLayers={trialListLayers}
      filters={<div className="commercial-toolbar"><Space wrap>
        <Input.Search key={filters.search ?? ""} defaultValue={filters.search} aria-label="搜索试标" placeholder="项目编号或名称" allowClear onSearch={value => applyFilters({ ...filters, search: value.trim() })} />
        <Button onClick={() => { setDraft(filters); setFilterOpen(true); }}>筛选</Button>
        {Object.entries(filters).filter(([, value]) => value).map(([key, value]) => <Tag key={key} closable onClose={() => { const next = { ...filters }; delete next[key]; applyFilters(next); }}>{({ search: "搜索", customer_id: "客户", pm_id: "PM", project_status: "项目状态", started_from: "开始日期起", started_to: "开始日期止", updated_from: "更新日期起", updated_to: "更新日期止" } as Record<string,string>)[key]}{key === "customer_id" || key === "pm_id" ? "已选" : `：${key === "project_status" ? enumLabel("project", value) : value}`}</Tag>)}
        {(status || Object.values(filters).some(Boolean)) && <Button onClick={() => { applyFilters({}); changeStatus(undefined); }}>清除条件</Button>}
      </Space></div>}
    >
      <Tabs activeKey={status ?? "ALL"} onChange={value => changeStatus(value === "ALL" ? undefined : value as TrialStatus)} items={[{ key: "ALL", label: "全部" }, ...trialStatuses.map(value => ({ key: value, label: enumLabel("trial", value) }))]} />
      <Drawer title="筛选" open={filterOpen} onClose={() => setFilterOpen(false)} footer={<Space><Button onClick={() => setDraft({})}>重置</Button><Button type="primary" onClick={() => { applyFilters(Object.fromEntries(Object.entries(draft).filter(([, v]) => v))); setFilterOpen(false); }}>确定</Button></Space>}>
        <Form layout="vertical">
          <Form.Item label="客户"><ProjectFilterSelect kind="customer" label="客户" value={draft.customer_id} onChange={v => setDraft({ ...draft, customer_id: v ?? "" })} /></Form.Item>
          <Form.Item label="项目经理"><ProjectFilterSelect kind="pm" label="项目经理" value={draft.pm_id} onChange={v => setDraft({ ...draft, pm_id: v ?? "" })} /></Form.Item>
          <Form.Item label="项目状态"><Select aria-label="项目状态" allowClear value={draft.project_status} onChange={value => setDraft({ ...draft, project_status: value ?? "" })} options={["WAITING_TRIAL", "TRIAL", "TRIAL_SUCCEEDED", "RETROSPECTIVE", "TRIAL_FAILED", "ENDED", "WAITING_QUOTE", "QUOTING", "ESTABLISHED", "WAITING_START", "OPERATING", "PAUSED", "DELIVERY_COMPLETED", "STAGE_DELIVERED", "FINAL_DELIVERED", "ACCEPTING", "SETTLING", "CLOSED", "VOIDED", "CANCELLED"].map(value => ({value, label: enumLabel("project",value)}))} /></Form.Item>
          {([ ["started_from", "开始日期起"], ["started_to", "开始日期止"], ["updated_from", "更新日期起"], ["updated_to", "更新日期止"] ] as const).map(([key,label]) => <Form.Item key={key} label={label}><DateInput value={draft[key]} onChange={v => setDraft({ ...draft, [key]: v ?? "" })} /></Form.Item>)}
        </Form>
      </Drawer>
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
              state.reload();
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
    </EntityListPage>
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
      description={`项目 #${trial.project_id} · 试标 #${trial.trial_id}`}
      actions={
        <Space wrap>
          <RecruitmentEntry source="TRIAL" projectId={trial.project_id} />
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
