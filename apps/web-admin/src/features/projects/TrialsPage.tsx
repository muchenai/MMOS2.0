import { personName } from "../../shared/presentation/personName";
import { useCallback, useState } from "react";
import { Alert, Button, Descriptions, Divider, Select, Space, Table } from "antd";
import { EntityListPage, FilterPanel, ObjectDetailPage, ProjectNameCell } from "@mmos/ui";
import { FileTextOutlined } from "@ant-design/icons";
import { api, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { enumLabel } from "../../shared/presentation/enumPresentation";
import { CodeValue } from "../../shared/presentation/DataValue";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { TrialActions } from "./TrialActions";
import { TrialSummary } from "./WorkflowSummary";

type TrialListItem = Schema["TrialListItem"];
type TrialStatus = Schema["TrialStatus"];
const trialStatuses: TrialStatus[] = ["IN_PROGRESS", "RETROSPECTIVE", "SUCCEEDED", "FAILED"];

const shown = (value: string | null) => value || "—";
const shownDate = formatDateTime;

export function TrialsList({ navigate }: { navigate: (path: string) => void }) {
  const [page, setPage] = useState(1);
  const [summaryRevision, setSummaryRevision] = useState(0);
  const [status, setStatus] = useState<TrialStatus>();
  const [mutationTrialId, setMutationTrialId] = useState<number | null>(null);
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
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table<TrialListItem>
          onRow={(row) => clickableRow(() => navigate(`/trials/${row.project_id}`))}
          size="small"
          rowKey="trial_id"
          dataSource={state.data.items}
          locale={{ emptyText: status ? "没有符合条件的试标" : "暂无试标" }}
          scroll={{ x: 1350 }}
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
            { title: "项目 ID", width: 90, dataIndex: "project_id" },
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
            {
              title: "结果",
              dataIndex: "result",
              render: (value: string) => <EnumTag domain="trialResult" value={value} />,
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
              }} onChanged={() => {
                state.reload();
                setSummaryRevision((value) => value + 1);
              }} />,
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
}: {
  id: number;
  navigate: (path: string) => void;
}) {
  const state = useResource(
    useCallback((signal: AbortSignal) => api.trial(id, signal), [id]),
    { refreshOnPermissionsChanged: true },
  );
  const mutation = useMutation(state.deny);
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  const trial = state.data;

  return (
    <ObjectDetailPage
      title={`试标详情 · 项目 ${trial.project_id}`}
      description={`试标 #${trial.trial_id} · 版本 ${trial.version}`}
      actions={
        <Space wrap>
          <Button onClick={() => navigate("/trials")}>返回试标列表</Button>

          <TrialActions trial={trial} onChanged={state.reload} mutation={mutation} />
        </Space>
      }
    >
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Descriptions bordered column={{ xs: 1, sm: 2 }} items={[
        {
          key: "project-status", label: "项目状态",
          children: <EnumTag domain="project" value={trial.project_status} />,
        },
        { key: "status", label: "试标状态", children: <EnumTag domain="trial" value={trial.status} /> },
        { key: "result", label: "当前结果", children: <EnumTag domain="trialResult" value={trial.result} /> },
        { key: "started", label: "开始时间", children: shownDate(trial.started_at) },
        { key: "first-result", label: "首次登记时间", children: shownDate(trial.first_result_at) },
        { key: "retrospective", label: "复盘完成时间", children: shownDate(trial.retrospective_completed_at) },
        { key: "failure", label: "失败原因", children: shown(trial.failure_reason) },
        { key: "content", label: "失败复盘内容", children: shown(trial.retrospective_content) },
        { key: "lessons", label: "经验教训", children: shown(trial.lessons_learned) },
        { key: "actions", label: "改进措施", children: shown(trial.improvement_actions) },
        { key: "material", label: "材料链接", children: shown(trial.material_url) },
      ]} />
      <Divider titlePlacement="left">结果修订历史</Divider>
      {trial.revisions.length === 0 ? (
        <p>暂无结果修订记录</p>
      ) : (
        trial.revisions.map((revision) => (
          <Descriptions
            key={revision.revision}
            bordered
            column={{ xs: 1, sm: 2 }}
            title={`第 ${revision.revision} 版${revision.is_correction ? " · 更正" : " · 首次登记"}`}
            items={[
              { key: "result", label: "结果", children: <EnumTag domain="trialResult" value={revision.result} /> },
              { key: "reason", label: "登记原因", children: shown(revision.reason) },
              { key: "actor", label: "登记人", children: personName(revision.recorded_by_name) },
              { key: "recorded", label: "登记时间", children: shownDate(revision.recorded_at) },
              { key: "failure", label: "失败原因", children: shown(revision.failure_reason) },
              { key: "lessons", label: "经验教训", children: shown(revision.lessons_learned) },
              { key: "actions", label: "改进措施", children: shown(revision.improvement_actions) },
              { key: "material", label: "材料链接", children: shown(revision.material_url) },
            ]}
          />
        ))
      )}
    </ObjectDetailPage>
  );
}
import { clickableRow } from "@mmos/ui";
