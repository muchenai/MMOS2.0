import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Form, Input, Modal, Space, Table, Select } from "antd";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { ApiError } from "../projects/api";
import { externalPeopleApi, type ExternalPerson, type ExternalPersonRow } from "./api";

export type Command = "verify" | "link" | "split" | 'project_conflict';
const labels = { verify: "核实身份", link: "关联档案", split: "拆分同名人员", project_conflict: '核对当前项目' };
export function ExternalPersonCommand({ command, person, factIds, onClose, onDenied, onChanged }: {
  command: Command; person: ExternalPerson; factIds: number[]; onClose: () => void; onDenied: (error: Error) => void; onChanged: (person: ExternalPerson) => void;
}) {
  const [reason, setReason] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [target, setTarget] = useState<ExternalPersonRow>();
  const [projectId, setProjectId] = useState<number>();
  const mutation = useMutation(onDenied);
  const valid = reason.trim().length > 0 && (command !== 'project_conflict' || !!projectId) && (command !== "link" || !!target) && (command !== "split" || displayName.trim().length > 0 && factIds.length > 0);
  const submit = () => {
    if (!valid) return;
    const body = { version: person.version, reason: reason.trim() };
    void mutation.run(() => command === 'project_conflict' ? externalPeopleApi.resolveProjectConflict(person.id, { ...body, project_id: projectId! }) : command === "verify" ? externalPeopleApi.verify(person.id, body)
      : command === "link" && target ? externalPeopleApi.link(person.id, { ...body, target_subject_id: target.id, target_version: target.version })
      : externalPeopleApi.split(person.id, { ...body, fact_ids: factIds, display_name: displayName.trim() }), onChanged);
  };
  return <Modal open title={labels[command]} onCancel={onClose} footer={<Space><Button onClick={onClose}>取消</Button><Button type="primary" disabled={!valid} loading={mutation.pending} onClick={submit}>{command === 'project_conflict' ? '确认当前项目' : command === "verify" ? "确认核实" : command === "link" ? "确认关联" : "确认拆分"}</Button></Space>} width={command === "link" ? 760 : 540}>
    <Form layout="vertical" disabled={mutation.pending}>
      <Alert type="warning" showIcon title={command === 'project_conflict' ? '确认实际工作的项目后，其他当前项目关系将结束，原始产出和关系历史保留。' : command === "link" ? "关联整份档案的来源与历史，须有全部项目管理权限。" : command === "split" ? `仅拆分已选的 ${factIds.length} 条产出记录，后续同名记录仍需人工核对。` : "请先核对来源记录与人员身份，再确认核实。"} style={{ marginBottom: 16 }} />
      {command === "link" && <LinkTarget excludedId={person.id} disabled={mutation.pending} value={target} onChange={setTarget} onDenied={onDenied} />}
      {command === 'project_conflict' && <Form.Item label="确认保留的当前项目" required><Select aria-label="确认保留的当前项目" value={projectId} onChange={setProjectId} options={person.projects.map(project => ({ value: project.project_id, label: `${project.project_code} ${project.project_name}` }))} /></Form.Item>}
      {command === "split" && <Form.Item label="拆分后姓名" required><Input aria-label="拆分后姓名" maxLength={128} value={displayName} onChange={event => setDisplayName(event.target.value)} /></Form.Item>}
      <Form.Item label="操作原因" required><Input.TextArea aria-label="操作原因" rows={3} maxLength={1000} value={reason} onChange={event => setReason(event.target.value)} /></Form.Item>
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
    </Form>
  </Modal>;
}

function LinkTarget({ excludedId, disabled, value, onChange, onDenied }: { excludedId: number; disabled: boolean; value?: ExternalPersonRow; onChange: (row: ExternalPersonRow) => void; onDenied: (error: Error) => void }) {
  const [query, setQuery] = useState({ search: "", offset: 0, limit: 10 });
  const state = useResource(useCallback((signal: AbortSignal) => externalPeopleApi.list(query, signal), [query]), { refreshOnPermissionsChanged: true });
  useEffect(() => {
    if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error);
  }, [state.error, onDenied]);
  return <Form.Item label="目标档案" required>
    <Input.Search disabled={disabled} aria-label="搜索关联目标" placeholder="按编号或姓名搜索后，明确选择目标" allowClear onSearch={search => setQuery({ search, offset: 0, limit: 10 })} style={{ marginBottom: 12 }} />
    {value && <Alert type="info" title={`已选：${value.subject_code} ${value.display_name}`} style={{ marginBottom: 12 }} />}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<ExternalPersonRow> size="small" rowKey="id" dataSource={state.data.items.filter(row => row.id !== excludedId)} scroll={{ x: 480 }}
      rowSelection={{ type: "radio", selectedRowKeys: value ? [value.id] : [], onSelect: row => onChange(row), getCheckboxProps: row => ({ disabled: disabled || !row.can_manage }) }}
      pagination={{ current: query.offset / 10 + 1, pageSize: 10, total: state.data.count, showSizeChanger: false, onChange: page => setQuery(current => ({ ...current, offset: (page - 1) * 10 })) }}
      columns={[{ title: "人员编号", dataIndex: "subject_code" }, { title: "来源姓名", dataIndex: "display_name" }, { title: "参与项目", render: (_, row) => row.projects.map(project => project.project_name).join("、") }]} />}
  </Form.Item>;
}
