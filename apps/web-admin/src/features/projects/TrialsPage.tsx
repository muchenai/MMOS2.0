import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { Alert, Select, Space, Table } from "antd";
import { EntityListPage, FilterPanel, ObjectDetailPage, ProjectNameCell } from "@mmos/ui";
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
import { TrialSummary } from "./WorkflowSummary";
import { quotationApi } from "../quotations/api";

type TrialListItem = Schema["TrialListItem"];
type TrialStatus = Schema["TrialStatus"];
const trialStatuses: TrialStatus[] = ["IN_PROGRESS", "RETROSPECTIVE", "SUCCEEDED", "FAILED"];

const shownDate = formatDateTime;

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
  const [page, setPage] = useState(1);
  const [summaryRevision, setSummaryRevision] = useState(0);
  const [status, setStatus] = useState<TrialStatus>();
  const [mutationTrialId, setMutationTrialId] = useState<number | null>(null);
  const { quotationNotice, afterResult: openQuotation } = useTrialQuotationResult(canViewQuotation, navigate);
  const changeStatus = (value: TrialStatus | undefined) => {
    setStatus(value);
    setPage(1);
    state.reload();
  };
  const loader = useCallback(
    (signal: AbortSignal) =>
      api.trials({ offset: (page - 1) * 20, limit: 20, ...(status ? { status } : {}) }, signal),
    [page, status],
  );
  const state = useResource(loader, { refreshOnPermissionsChanged: true });
  // Requests belong to the page: filtering may unmount the initiating row.
  const mutation = useMutation((error) => {
    state.deny(error);
    setSummaryRevision(value => value + 1);
  });
  const afterResult = (result?: Schema["TrialOut"]) => {
    state.reload();
    setSummaryRevision(value => value + 1);
    openQuotation(result);
  };

  return (
    <EntityListPage variant="commercial" title="试标管理" description="查看权限范围内的试标记录与结果修订。" summary={<TrialSummary key={summaryRevision} />}
      filters={<FilterPanel onClear={() => changeStatus(undefined)}>
        <Select<TrialStatus>
          id="trial-status-filter"
          aria-label="试标状态"
          placeholder="全部状态"
          value={status}
          allowClear
          virtual={false}
          style={{ minWidth: 180 }}
          options={trialStatuses.map((value) => ({ value, label: enumLabel("trial", value) }))}
          onChange={changeStatus}
        />
      </FilterPanel>}
    >
      {mutation.error && state.data && <Alert type="error" title={mutation.error.message} />}
      {quotationNotice && <Alert type="info" title={quotationNotice} />}
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table<TrialListItem>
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
