import { useCallback, useState } from "react";
import { Button, Collapse, Modal, Select, Space, Table, Tag } from "antd";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { useClampPage } from "../../shared/navigation/usePersistedState";
import { RecruitmentEntry } from "../recruitment/RecruitmentEntry";
import { RecruitmentRequestDetail } from "../recruitment/RecruitmentRequestDetail";
import { recruitmentApi, type RecruitmentRequest } from "../recruitment/api";
import { statuses, statusColors } from "../recruitment/recruitmentLabels";
import { ProjectRecruitment } from "./ProjectRecruitment";
import { ProjectMemberProgress } from "./ProjectMemberProgress";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";
import "./project-recruitment-dialog.css";

export function ProjectRecruitmentPanel({ projectId, memberActions, hasRecruitmentList }: {
  projectId: number; memberActions?: string[]; hasRecruitmentList?: boolean;
}) {
  if (memberActions && !hasRecruitmentList)
    return <MemberRecruitment key={projectId} projectId={projectId} actions={memberActions} />;
  return <ProjectRecruitmentContent key={projectId} projectId={projectId}
    showProgress={memberActions?.includes("recruitment_read")} />;
}

function MemberRecruitment({ projectId, actions }: { projectId: number; actions: string[] }) {
  const [lastRequest, setLastRequest] = useState<number>();
  return <section aria-label="项目招聘">
    {actions.includes("recruitment") && <RecruitmentEntry source="PROJECT" projectId={projectId}
      label="发起提报" onSaved={request => setLastRequest(request.id)} />}
    {actions.includes("recruitment_read") && <ProjectMemberProgress key={lastRequest} projectId={projectId} section="recruitment" />}
  </section>;
}

function ProjectRecruitmentContent({ projectId, showProgress }: { projectId: number; showProgress?: boolean }) {
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<string>();
  const [page, setPage] = useState(1);
  const [detailId, setDetailId] = useState<number>();
  const [history, setHistory] = useState(false);
  const state = useResource(useCallback((signal: AbortSignal) => recruitmentApi.list({
    project_id: projectId, search, status, offset: (page - 1) * 20, limit: 20,
  }, signal), [projectId, search, status, page]), { refreshOnPermissionsChanged: true });
  useClampPage(state.data?.total, page, 20, setPage);
  const hasFilters = Boolean(search || status);
  const clearFilters = () => { setSearch(""); setStatus(undefined); setPage(1); };
  return <section aria-label="项目招聘">
    {showProgress && <ProjectMemberProgress key={state.data?.total} projectId={projectId} section="recruitment" />}
    <Space wrap style={{ marginBottom: 16 }}>
      <ControlledSearchInput aria-label="搜索招聘岗位" placeholder="岗位" value={search} onSearch={value => { setSearch(value); setPage(1); }} />
      <Select aria-label="招聘状态" placeholder="全部状态" allowClear value={status} style={{ width: 140 }} options={Object.entries(statuses).map(([value, label]) => ({ value, label }))} onChange={value => { setStatus(value); setPage(1); }} />
      {hasFilters && <Button onClick={clearFilters}>清除条件</Button>}
      <RecruitmentEntry source="PROJECT" projectId={projectId} label="发起提报" onSaved={request => { state.reload(); setDetailId(request.id); }} />
    </Space>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<RecruitmentRequest>
      rowKey="id" dataSource={state.data.items} scroll={{ x: 760 }} locale={{ emptyText: "暂无招聘提报" }}
      pagination={{ current: page, total: state.data.total, pageSize: 20, showSizeChanger: false, onChange: setPage }}
      columns={[
        { title: "编号", render: (_, row) => <Button type="link" onClick={() => setDetailId(row.id)}>#{row.id}</Button> },
        { title: "岗位", dataIndex: "position_name" }, { title: "需求人数", dataIndex: "headcount" },
        { title: "对接HR", dataIndex: "hr_name", render: (value, row) => value || (row.status === "PENDING_ASSIGNMENT" ? "待分配" : "—") },
        { title: "截止日期", dataIndex: "deadline" },
        { title: "状态", dataIndex: "status", render: value => <Tag color={statusColors[value]}>{statuses[value] ?? value}</Tag> },
        { title: "操作", render: (_, row) => <Button type="link" onClick={() => setDetailId(row.id)}>查看</Button> },
      ]}
    />}
    <Collapse activeKey={history ? ["history"] : []} onChange={keys => setHistory(keys.includes("history"))} items={[
      { key: "history", label: "历史记录", children: history && <ProjectRecruitment projectId={projectId} /> },
    ]} />
    <Modal title={`招聘提报 #${detailId ?? ""}`} centered width={960} footer={null} destroyOnHidden
      className="project-recruitment-dialog" open={detailId !== undefined} onCancel={() => setDetailId(undefined)}>
      {detailId !== undefined && <RecruitmentRequestDetail key={detailId} id={detailId} projectId={projectId} inDialog onChanged={state.reload} />}
    </Modal>
  </section>;
}
