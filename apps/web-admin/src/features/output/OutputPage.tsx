import { useCallback, useEffect, useState } from "react";
import { Button, Card, Input, Modal, Select, Space, Table, Tag, App, Tabs } from "antd";
import { outputApi, sourceStatus, type OutputConfig } from "./api";
import { OutputSourceForm, OutputSourceSummary } from "./OutputSourceForm";
import { useResource } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { refreshTodos } from "../todos/api";
import { hasBusinessAccess } from "../projects/permissions";
import type { Capabilities } from "../projects/api";
import { OutputDetail } from "./OutputDetail";
import { OutputPersonDetail } from "./OutputPersonDetail";
import { OutputJobDetail } from "./OutputTasks";
import { ResourceState } from "../projects/ResourceState";
function OutputSources() {
  const { message } = App.useApp();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<OutputConfig>();
  useEffect(() => { const clear = () => setSelected(undefined); window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear); return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear); }, []);
  const state = useResource(useCallback((signal: AbortSignal) => outputApi.list({ search, state: status, offset: (page - 1) * 20, limit: 20 }, signal), [search, status, page]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <Card title="产出收集" extra={<Input.Search aria-label="搜索产出项目" placeholder="搜索项目编号或名称" allowClear onSearch={value => { setSelected(undefined); setSearch(value); setPage(1); }} style={{ width: "min(260px, 45vw)" }} />}>
    <Select aria-label="来源状态筛选" value={status} style={{ width: 160, marginBottom: 16 }} options={[{ value: "", label: "全部来源状态" }, ...Object.entries(sourceStatus).map(([value, label]) => ({ value, label }))]} onChange={value => { setSelected(undefined); setStatus(value); setPage(1); }} />
    <Table rowKey="project_id" size="small" scroll={{ x: 900 }} dataSource={state.data.items} locale={{ emptyText: "暂无可访问项目，请确认项目 PM / PA 分工和产出来源权限。" }} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: value => { setSelected(undefined); setPage(value); } }} columns={[
      { title: "项目编号", dataIndex: "project_code" }, { title: "项目名称", dataIndex: "project_name" },
      { title: "PM", dataIndex: "pm_name", render: value => value || "—" }, { title: "PA", dataIndex: "pa_name", render: value => value || "—" },
      { title: "来源类型", dataIndex: "kind", render: (value, row) => row.status === "UNCONFIGURED" ? "—" : value === "FILE" ? "文件" : "飞书表格" },
      { title: "来源状态", dataIndex: "status", render: value => <Tag color={value === "CONFIGURED" ? "success" : value === "NEEDS_VALIDATION" ? "warning" : "default"}>{sourceStatus[value]}</Tag> },
      { title: "缺失列", render: (_, row) => row.validated_at ? row.missing_columns.length : "—" },
      { title: "操作", render: (_, row) => <Button size="small" onClick={() => setSelected(row)}>{row.can_edit ? "配置来源" : "查看来源"}</Button> },
    ]} />
    <Modal title="产出来源配置" open={Boolean(selected)} destroyOnHidden footer={null} width={640} style={{ maxWidth: "calc(100vw - 32px)" }} onCancel={() => setSelected(undefined)}>
      {selected && <Space orientation="vertical" style={{ width: "100%" }}><OutputSourceSummary config={selected} />{selected.can_edit && <OutputSourceForm key={`${selected.project_id}-${selected.version}`} config={selected} onDenied={error => { setSelected(undefined); state.deny(error); }} onSaved={() => { setSelected(undefined); refreshTodos(); state.reload(); void message.success("产出来源配置已保存"); }} />}</Space>}
    </Modal>
  </Card>;
}

function FactProjects({ navigate }: { navigate: (path: string) => void }) {
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => outputApi.projects({ search, offset: (page - 1) * 20, limit: 20 }, signal), [search, page]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <Card title="项目产出" extra={<Input.Search aria-label="搜索项目产出" placeholder="搜索项目编号或名称" allowClear onSearch={value => { setSearch(value); setPage(1); }} style={{ width: 'min(260px, 45vw)' }} />}>
    <Table rowKey="project_id" size="small" scroll={{ x: 650 }} dataSource={state.data.items} pagination={{ current: page, total: state.data.count, pageSize: 20, showSizeChanger: false, onChange: setPage }} columns={[
      { title: '项目编号', dataIndex: 'project_code' }, { title: '项目名称', dataIndex: 'project_name' },
      { title: '来源状态', dataIndex: 'source_status', render: value => <Tag>{sourceStatus[value] || '—'}</Tag> }, { title: '来源版本', dataIndex: 'source_version' },
      { title: '操作', render: (_, project) => <Button onClick={() => navigate(`/outputs/projects/${project.project_id}`)}>查看产出</Button> },
    ]} />
  </Card>;
}
export default function OutputPage({ path = '/outputs', navigate = () => {}, capabilities }: { path?: string; navigate?: (path: string) => void; capabilities?: Capabilities }) {
  const canConfigure = !capabilities || hasBusinessAccess(capabilities, 'annotation.view_project_output_configuration') || hasBusinessAccess(capabilities, 'annotation.manage_project_output_configuration');
  const canFacts = Boolean(capabilities && (hasBusinessAccess(capabilities, 'annotation.view_project_output') || hasBusinessAccess(capabilities, 'annotation.sync_project_output')));
  const person = /^\/outputs\/projects\/(\d+)\/people\/(.+)$/.exec(path);
  if (person) return <OutputPersonDetail key={path} projectId={Number(person[1])} personKey={decodeURIComponent(person[2])} navigate={navigate} />;
  const project = /^\/outputs\/projects\/(\d+)$/.exec(path);
  if (project) return <OutputDetail key={path} projectId={Number(project[1])} navigate={navigate} canConfigure={canConfigure} />;
  const job = /^\/outputs\/jobs\/(\d+)$/.exec(path);
  if (job) return <OutputJobDetail key={path} jobId={Number(job[1])} navigate={navigate} />;
  if (!canFacts) return <OutputSources />;
  return <Tabs destroyOnHidden items={[{ key: 'facts', label: '项目产出', children: <FactProjects navigate={navigate} /> }, ...(canConfigure ? [{ key: 'sources', label: '来源配置', children: <OutputSources /> }] : [])]} />;
}
