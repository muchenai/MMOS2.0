import { useCallback, useState } from "react";
import { Button, Collapse, Drawer, Input, Select, Space, Table, Tag } from "antd";
import { RecruitmentEntry } from "../recruitment/RecruitmentEntry";
import { RecruitmentRequestDetail } from "../recruitment/RecruitmentRequestDetail";
import { recruitmentApi, type RecruitmentRequest } from "../recruitment/api";
import { statuses } from "../recruitment/recruitmentLabels";
import { ProjectRecruitment } from "./ProjectRecruitment";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";
import { ProjectMemberProgress } from "./ProjectMemberProgress";

export function ProjectRecruitmentPanel({ projectId, memberRead = false, memberSubmit = false, legacyRead = true }: { projectId: number; memberRead?: boolean; memberSubmit?: boolean; legacyRead?: boolean }) {
  // Remount all project-scoped state when the parent switches projects.
  return <>
    {memberRead && <ProjectMemberProgress projectId={projectId} section="recruitment" />}
    {(legacyRead || memberSubmit) && <ProjectRecruitmentContent key={projectId} projectId={projectId} historyAllowed={legacyRead} />}
  </>;
}

function ProjectRecruitmentContent({ projectId, historyAllowed }: { projectId: number; historyAllowed: boolean }) {
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<string>();
  const [page, setPage] = useState(1);
  const [detailId, setDetailId] = useState<number>();
  const [history, setHistory] = useState(false);
  const state = useResource(useCallback((signal: AbortSignal) => recruitmentApi.list({
    project_id: projectId, search, status, offset: (page - 1) * 20, limit: 20,
  }, signal), [projectId, search, status, page]), { refreshOnPermissionsChanged: true });
  return <section aria-label="项目招聘">
    <Space wrap style={{ marginBottom: 16 }}>
      <Input.Search aria-label="搜索招聘岗位" placeholder="岗位" allowClear onSearch={value => { setSearch(value); setPage(1); }} />
      <Select aria-label="招聘状态" placeholder="全部状态" allowClear value={status} style={{ width: 140 }} options={Object.entries(statuses).map(([value, label]) => ({ value, label }))} onChange={value => { setStatus(value); setPage(1); }} />
      <RecruitmentEntry source="PROJECT" projectId={projectId} label="发起提报" onSaved={request => { state.reload(); setDetailId(request.id); }} />
    </Space>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<RecruitmentRequest>
      rowKey="id" dataSource={state.data.items} scroll={{ x: 760 }} locale={{ emptyText: "暂无招聘提报" }}
      pagination={{ current: page, total: state.data.total, pageSize: 20, showSizeChanger: false, onChange: setPage }}
      columns={[
        { title: "编号", render: (_, row) => <Button type="link" onClick={() => setDetailId(row.id)}>#{row.id}</Button> },
        { title: "岗位", dataIndex: "position_name" }, { title: "需求人数", dataIndex: "headcount" },
        { title: "对接HR", dataIndex: "hr_name", render: value => value || "待分配" },
        { title: "截止日期", dataIndex: "deadline" },
        { title: "状态", dataIndex: "status", render: value => <Tag>{statuses[value] ?? value}</Tag> },
        { title: "操作", render: (_, row) => <Button type="link" onClick={() => setDetailId(row.id)}>查看</Button> },
      ]}
    />}
    {historyAllowed && <Collapse activeKey={history ? ["history"] : []} onChange={keys => setHistory(keys.includes("history"))} items={[
      { key: "history", label: "历史记录", children: history && <ProjectRecruitment projectId={projectId} canEdit={false} operating={false} historyOnly /> },
    ]} />}
    <Drawer title="招聘详情" open={detailId !== undefined} onClose={() => setDetailId(undefined)} size={960} destroyOnHidden>
      {detailId !== undefined && <RecruitmentRequestDetail key={detailId} id={detailId} projectId={projectId} onChanged={state.reload} />}
    </Drawer>
  </section>;
}
