import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Form, Input, Modal, Space, Table, Typography } from "antd";
import { ApiError, api, type Schema } from "./api";
import { useMutation, useResource } from "./useResource";
import { ResourceState } from "./ResourceState";
import { PmoPmSelect } from "./PmoPmSelect";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

type Requirement = Schema["PmoRequirementPage"]["items"][number];

export function PmoApplicationPicker({ navigate, onClose, requirement }: { navigate: (path: string) => void; onClose: () => void; requirement?: Requirement }) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [selectedId, setSelectedId] = useState<number>();
  const [pmId, setPmId] = useState<number>();
  const [staleRequirement, setStaleRequirement] = useState(false);
  const active = useRef(true);
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  const state = useResource(useCallback((signal: AbortSignal) => requirement
    ? Promise.resolve({ count: 1, items: [requirement] })
    : api.pmoRequirements({ search, offset: (page - 1) * 20, limit: 20 }, signal), [search, page, requirement]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(state.deny);
  useEffect(() => {
    active.current = true;
    const revoke = () => { active.current = false; onClose(); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, revoke);
    return () => { active.current = false; window.removeEventListener(PERMISSIONS_CHANGED_EVENT, revoke); };
  }, [onClose]);
  const selected = staleRequirement ? undefined : requirement ?? state.data?.items.find(row => row.id === selectedId);
  const next = () => {
    if (!active.current || !selected || !pmId || mutation.pending || state.loading) return;
    const payload = { requirement_id: selected.id, version: selected.version, pm_id: pmId };
    const content = JSON.stringify(payload);
    if (attempt.current?.content !== content) attempt.current = { content, key: createIdempotencyKey() };
    void mutation.run(async () => {
      try { return await api.createPmoApplication({ ...payload, idempotency_key: attempt.current!.key }); }
      catch (error) { if (error instanceof ApiError && error.status === 409) { setSelectedId(undefined); if (requirement) setStaleRequirement(true); state.reload(); } throw error; }
    }, application => { if (active.current) navigate(`/applications/${application.id}`); });
  };
  return <Modal open title="发起立项申请" width={800} onCancel={onClose} onOk={next} okText="创建草稿并填写" cancelText="取消" confirmLoading={mutation.pending} okButtonProps={{ disabled: !selected || !pmId || state.loading, "aria-label": "创建草稿并填写" }} cancelButtonProps={{ disabled: mutation.pending }} closable={!mutation.pending} mask={{ closable: !mutation.pending }}>
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Typography.Paragraph>选择可用需求并指定项目 PM。创建草稿后补齐资料，再确认直接立项；发起人保留为当前 PMO。</Typography.Paragraph>
      <Form layout="vertical"><Form.Item label="项目 PM" htmlFor="pmo-project-pm" required><PmoPmSelect id="pmo-project-pm" value={pmId} onChange={setPmId} disabled={mutation.pending} /></Form.Item></Form>
      {requirement ? <Typography.Paragraph>来源需求：<Typography.Text strong>{requirement.label}</Typography.Text></Typography.Paragraph> : <Input.Search aria-label="搜索 PMO 可用需求" allowClear disabled={mutation.pending} onSearch={value => { setSearch(value.trim()); setPage(1); setSelectedId(undefined); state.reload(); }} />}
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : !requirement && <Table<Requirement> rowKey="id" size="small" dataSource={state.data.items} columns={[{ title: "需求 · 客户", dataIndex: "label" }]} rowSelection={{ type: "radio", selectedRowKeys: selected ? [selected.id] : [], onChange: ids => setSelectedId(Number(ids[0])), getCheckboxProps: row => ({ disabled: mutation.pending, "aria-label": `选择需求 ${row.label}` }) }} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, disabled: mutation.pending, onChange: value => { setPage(value); setSelectedId(undefined); state.reload(); } }} />}
    </Space>
  </Modal>;
}
