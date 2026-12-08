import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Alert, Button, Form, Input, Modal, Select, Space, Table } from 'antd';
import { useStickyStack } from '@mmos/ui';
import { ApiError } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { syncApi, type MappingKind, type SyncSchema } from './api';

const mappingLayers = [':scope > .sync-mapping-filters'];

type Mapping = SyncSchema['MappingOut'];
export function MappingEditor({ config, enabled, onChanged, onDenied, approval = false }: { config: SyncSchema['SyncConfigurationOut']; enabled: boolean; onChanged: () => void; onDenied: (error: Error) => void; approval?: boolean }) {
  const list = useRef<HTMLDivElement>(null);
  useStickyStack(list, mappingLayers);
  const [kind, setKind] = useState<MappingKind>(approval ? 'departments' : 'persons');
  const [page, setPage] = useState(1);
  const [q, setQ] = useState('');
  const [editing, setEditing] = useState<Mapping | null | undefined>();
  const rows = useResource(useCallback((signal: AbortSignal) => (approval ? syncApi.approvalMappings : syncApi.mappings)(config.id, kind, signal, (page - 1) * 20, q), [config.id, kind, page, q, approval]), { refreshOnPermissionsChanged: true });
  useEffect(() => {
    if (rows.error instanceof ApiError && [401, 403, 404].includes(rows.error.status)) onDenied(rows.error);
  }, [rows.error, onDenied]);
  const person = kind === 'persons' && !approval;
  return <div ref={list}><Space wrap className="sync-mapping-filters" style={{ width: '100%' }}><Select aria-label="映射类型" value={kind} onChange={value => { setKind(value); setPage(1); setEditing(undefined); }} options={[...(!approval ? [{ value: 'persons', label: '人员映射' }] : []), { value: 'departments', label: '部门映射' }, { value: 'positions', label: '职位映射' }, ...(approval ? [{ value: 'work-locations', label: '工作地点映射' }] : [])]} /><Input.Search aria-label="搜索映射" placeholder={approval ? '搜索审批选项原文' : '搜索目标名称或外部标识'} onSearch={value => { setQ(value); setPage(1); }} />{person ? <Button href="/people?identity_links=1">前往人员关联预检</Button> : enabled && <Button onClick={() => setEditing(null)}>新建明确映射</Button>}</Space>
    {person && <Alert type="info" title="人员身份请从主库预检后确认关联；仅关联身份，不开通登录。" />}
    {!rows.data ? <ResourceState error={rows.error} reload={rows.reload} /> : <Table sticky rowKey="id" dataSource={rows.data.items} pagination={{ current: page, pageSize: 20, total: rows.data.total, showSizeChanger: false, onChange: setPage }} scroll={{ x: 680 }} columns={approval ? [{ title: '审批选项原文', dataIndex: 'external_value' }, { title: '主库目标', dataIndex: 'target_name' }, { title: '映射版本', dataIndex: 'version' }, { title: '操作', render: (_, row) => enabled && <Button type="link" onClick={() => setEditing(row)}>编辑映射</Button> }] : [{ title: '主库对象', dataIndex: 'target_name' }, { title: '员工编号', dataIndex: 'employee_no' }, { title: '外部标识', dataIndex: 'external_value' }, { title: '版本', dataIndex: 'version' }, { title: '操作', render: (_, row) => person ? <Button type="link" href={`/people/${row.target_id}`}>查看人员关联</Button> : enabled && <Button type="link" onClick={() => setEditing(row)}>编辑映射</Button> }]} />}
    {!person && enabled && editing !== undefined && <MappingForm key={`${kind}:${editing?.id ?? 'new'}`} config={config} kind={kind} row={editing} approval={approval} onClose={() => setEditing(undefined)} onSaved={() => { setEditing(undefined); rows.reload(); onChanged(); }} onDenied={onDenied} />}
  </div>;
}

function MappingForm({ config, kind, row, onClose, onSaved, onDenied, approval }: { config: SyncSchema['SyncConfigurationOut']; kind: MappingKind; row: Mapping | null; onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void; approval: boolean }) {
  const active = useRef(true);
  useLayoutEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  const [q, setQ] = useState(row?.target_name ?? '');
  const [form] = Form.useForm<{ target_id: number; external: string; user_id?: string; union_id?: string }>();
  const targets = useResource(useCallback((signal: AbortSignal) => syncApi.targets(kind, q, signal), [kind, q]));
  const mutation = useMutation(onDenied);
  const save = (values: { target_id: number; external: string; user_id?: string; union_id?: string }) => {
    if (!active.current) return;
    const target = targets.data?.find(candidate => candidate.id === values.target_id);
    if (!target) return;
    const common = { config_version: config.version, target_version: target.version, expected_version: row?.version ?? null };
    if (approval) {
      void mutation.run(() => syncApi.saveApprovalMapping(config.id, kind, { ...common, target_id: target.id, external_value: values.external }), onSaved);
      return;
    }
    if (kind === 'persons') return;
    void mutation.run(() => kind === 'departments' ? syncApi.saveDepartmentMapping(config.id, target.id, { ...common, external_id: values.external }) : syncApi.savePositionMapping(config.id, target.id, { ...common, external_value: values.external, external_value_type: 'JOB_TITLE' }), onSaved);
  };
  return <Modal open title="明确映射到主库对象" footer={null} onCancel={onClose} destroyOnHidden>
    <Alert type="info" showIcon title={approval ? '按申请选项原文关联部门、职位或工作地点。' : '请核实外部 ID；保存后重新预览。'} />
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
    {targets.error && <ResourceState error={targets.error} reload={targets.reload} />}
    <Form form={form} layout="vertical" onFinish={save} initialValues={{ target_id: row?.target_id, external: row?.external_value, user_id: row?.user_id ?? '', union_id: row?.union_id ?? '' }}>
      <Form.Item label="主库对象" name="target_id" rules={[{ required: true }]}><Select showSearch filterOption={false} onSearch={setQ} disabled={!!row && !approval} loading={targets.loading} options={(targets.data ?? []).map(target => ({ value: target.id, label: target.label }))} /></Form.Item>
      <Form.Item label={approval ? '审批选项原文' : kind === 'persons' ? '飞书 open_id' : kind === 'departments' ? '飞书 open_department_id' : '飞书 job_title 文本'} name="external" rules={[{ required: true }]}><Input maxLength={approval ? 256 : 128} disabled={approval && !!row} /></Form.Item>
      {kind === 'persons' && <><Form.Item label="飞书 user_id（选填）" name="user_id"><Input maxLength={128} /></Form.Item><Form.Item label="飞书 union_id（选填）" name="union_id"><Input maxLength={128} /></Form.Item></>}
      <Space><Button type="primary" htmlType="submit" loading={mutation.pending} disabled={!targets.data?.length}>保存明确映射</Button><Button onClick={onClose}>取消</Button></Space>
    </Form>
  </Modal>;
}
