import { useCallback, useState } from "react";
import { Button, Descriptions, Divider, Space, Table, Tag } from "antd";
import { EntityListPage, ObjectDetailPage } from "@enterprise-erp/ui";
import { api, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";
import { projectStatusLabel } from "./fieldDefinitions";
import { TrialActions } from "./TrialActions";

type TrialListItem = Schema["TrialListItem"];

const statusLabels: Record<string, string> = {
  IN_PROGRESS: "试标中",
  RETROSPECTIVE: "复盘中",
  SUCCEEDED: "试标成功",
  FAILED: "试标失败",
};
const resultLabels: Record<string, string> = {
  SUCCESS: "成功",
  FAILURE: "失败",
};
const shown = (value: string | null) => value || "—";
const shownDate = (value: string | null) =>
  value ? new Date(value).toLocaleString() : "—";

export function TrialsList({ navigate }: { navigate: (path: string) => void }) {
  const [page, setPage] = useState(1);
  const loader = useCallback(
    (signal: AbortSignal) =>
      api.trials({ offset: (page - 1) * 20, limit: 20 }, signal),
    [page],
  );
  const state = useResource(loader);

  return (
    <EntityListPage title="试标管理" description="查看权限范围内的试标记录与结果修订。">
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table<TrialListItem>
          rowKey="trial_id"
          dataSource={state.data.items}
          locale={{ emptyText: "暂无试标" }}
          scroll={{ x: 980 }}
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
            { title: "项目编号", dataIndex: "project_code" },
            { title: "项目 ID", dataIndex: "project_id" },
            {
              title: "项目名称",
              dataIndex: "project_name",
              render: (value: string, row) => (
                <Button type="link" onClick={() => navigate(`/trials/${row.project_id}`)}>
                  {value}
                </Button>
              ),
            },
            {
              title: "试标状态",
              dataIndex: "status",
              render: (value: string) => <Tag>{statusLabels[value] ?? value}</Tag>,
            },
            {
              title: "项目状态",
              dataIndex: "project_status",
              render: (value: string) => <Tag>{projectStatusLabel(value)}</Tag>,
            },
            {
              title: "结果",
              dataIndex: "result",
              render: (value: string) => shown(resultLabels[value] ?? value),
            },
            { title: "开始时间", dataIndex: "started_at", render: shownDate },
            { title: "更新时间", dataIndex: "updated_at", render: shownDate },
            {
              title: "操作",
              key: "actions",
              render: (_, row) => <TrialActions trial={row} onChanged={state.reload} onDenied={state.deny} />,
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
  );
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
          <Button onClick={state.reload}>刷新试标</Button>
          <TrialActions trial={trial} onChanged={state.reload} onDenied={state.deny} />
        </Space>
      }
    >
      <Descriptions bordered column={{ xs: 1, sm: 2 }} items={[
        {
          key: "project-status", label: "项目状态",
          children: <Tag>{projectStatusLabel(trial.project_status)}</Tag>,
        },
        { key: "status", label: "试标状态", children: <Tag>{statusLabels[trial.status] ?? trial.status}</Tag> },
        { key: "result", label: "当前结果", children: shown(resultLabels[trial.result] ?? trial.result) },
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
              { key: "result", label: "结果", children: shown(resultLabels[revision.result] ?? revision.result) },
              { key: "reason", label: "登记原因", children: shown(revision.reason) },
              { key: "actor", label: "登记人 ID", children: revision.recorded_by_id },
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
