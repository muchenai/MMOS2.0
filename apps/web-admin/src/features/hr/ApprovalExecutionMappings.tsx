import { useCallback, useRef, useState } from 'react';
import { Alert, Button, Form, Input, Modal, Select, Space, Table, Typography } from 'antd';
import { useStickyStack } from '@mmos/ui';
import type { Capabilities, Schema } from '../projects/api';
import { canOperate } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { syncApi } from '../organization-sync/api';
import { ControlledSearchInput } from '../../shared/navigation/ControlledSearchInput';
import { useClampPage, usePersistedEntityState } from '../../shared/navigation/usePersistedState';
import { hrApi } from './api';

type Kind = 'departments' | 'positions';
type Props = { configId: number; configVersion: number; capabilities: Capabilities; enabled: boolean; onSaved: () => void; onDenied: (error: Error) => void };
const choices: { value: Kind; label: string; permission: string; writePermission: string }[] = [
  { value: 'departments', label: '部门映射', permission: 'organization.view_departments', writePermission: 'organization.edit_department' },
  { value: 'positions', label: '职位映射', permission: 'organization.view_positions', writePermission: 'organization.edit_position' },
];

export function ApprovalExecutionMappings(props: Props) {
  const options = choices.filter(option => canOperate(props.capabilities, option.permission));
  if (!props.enabled || !canOperate(props.capabilities, 'integration.view_sync') || !canOperate(props.capabilities, 'integration.manage_mapping') || !options.length) return null;
  return <MappingList key={options.map(option => option.value).join(',')} {...props} options={options} />;
}

const mappingLayers = [':scope > .approval-mapping-filters'];

type ExecutionMappingViewState = { kind: Kind; q: string; page: number };

function MappingList({ configId, configVersion, capabilities, onSaved, onDenied, options }: Props & { options: typeof choices }) {
  const list = useRef<HTMLDivElement>(null);
  useStickyStack(list, mappingLayers);
  const [view, setView] = usePersistedEntityState<ExecutionMappingViewState>(
    'hr.directorySync.executionMappings',
    configId,
    () => ({ kind: options[0].value, q: '', page: 1 }),
    {
      normalize: (raw, fallback) => {
        if (!raw || typeof raw !== 'object') return fallback;
        const candidate = raw as Partial<ExecutionMappingViewState>;
        const kind = options.some(option => option.value === candidate.kind)
          ? (candidate.kind as Kind)
          : fallback.kind;
        return {
          kind,
          q: typeof candidate.q === 'string' ? candidate.q : '',
          page: typeof candidate.page === 'number' && Number.isInteger(candidate.page) && candidate.page >= 1 ? candidate.page : 1,
        };
      },
    },
  );
  const kind = options.some(option => option.value === view.kind) ? view.kind : options[0].value;
  const { q, page } = view;
  const rows = useResource(useCallback((signal: AbortSignal) => syncApi.approvalMappings(configId, kind, signal, (page - 1) * 20, q), [configId, kind, q, page]), { refreshOnPermissionsChanged: true });
  const handleClampPage = useCallback((nextPage: number) => {
    setView(prev => (prev.page === nextPage ? prev : { ...prev, page: nextPage }));
  }, [setView]);
  useClampPage(rows.data?.total, page, 20, handleClampPage);
  const canWrite = canOperate(capabilities, options.find(option => option.value === kind)?.writePermission ?? '');
  const [editing, setEditing] = useState<Schema['MappingOut'] | null | undefined>();
  return <div ref={list}>
    <Typography.Title level={3}>审批选项映射</Typography.Title>
    <Space wrap size={8} className="approval-mapping-filters" style={{ width: '100%', marginBottom: 12 }}>
      <Select aria-label="审批目标映射类型" style={{ minWidth: 120 }} value={kind} options={options} onChange={value => { setEditing(undefined); setView({ kind: value, page: 1, q: '' }); }} />
      <ControlledSearchInput
        aria-label="搜索审批选项映射"
        placeholder="搜索审批选项原文"
        style={{ width: 240, maxWidth: '100%' }}
        value={q}
        onSearch={value => setView(prev => ({ ...prev, q: value, page: 1 }))}
      />
      {q && <Button onClick={() => setView(prev => ({ ...prev, q: '', page: 1 }))}>清除条件</Button>}
      {canWrite && rows.data && <Button onClick={() => setEditing(null)}>新建明确映射</Button>}
    </Space>
    {!rows.data ? <ResourceState error={rows.error} reload={rows.reload} /> : <LoadedMappings key={`${configId}:${kind}:${q}:${page}:${canWrite}`} canWrite={canWrite} configId={configId} configVersion={configVersion} kind={kind} data={rows.data} page={page} editing={editing} setEditing={setEditing} onPage={nextPage => setView(prev => ({ ...prev, page: nextPage }))} onSaved={() => { setEditing(undefined); rows.reload(); onSaved(); }} onDenied={error => { rows.deny(error); onDenied(error); }} />}
  </div>;
}

function LoadedMappings({ configId, configVersion, canWrite, kind, data, page, editing, setEditing, onPage, onSaved, onDenied }: { configId: number; configVersion: number; canWrite: boolean; kind: Kind; data: Awaited<ReturnType<typeof syncApi.approvalMappings>>; page: number; editing: Schema['MappingOut'] | null | undefined; setEditing: (value: Schema['MappingOut'] | null | undefined) => void; onPage: (page: number) => void; onSaved: () => void; onDenied: (error: Error) => void }) {
  return <>
    <Table sticky rowKey="id" dataSource={data.items} scroll={{ x: 640 }} pagination={{ current: page, pageSize: 20, total: data.total, showSizeChanger: false, onChange: onPage }} columns={[
      { title: '审批选项原文', dataIndex: 'external_value' }, { title: '主库目标', dataIndex: 'target_name' }, { title: '映射版本', dataIndex: 'version' },
      { title: '操作', render: (_, row) => canWrite && <Button type="link" onClick={() => setEditing(row)}>编辑映射</Button> },
    ]} />
    {canWrite && editing !== undefined && <MappingForm key={editing?.id ?? 'new'} configId={configId} configVersion={configVersion} kind={kind} row={editing} onSaved={onSaved} onDenied={onDenied} onCancel={() => setEditing(undefined)} />}
  </>;
}

function MappingForm({ configId, configVersion, kind, row, onSaved, onDenied, onCancel }: { configId: number; configVersion: number; kind: Kind; row: Schema['MappingOut'] | null; onSaved: () => void; onDenied: (error: Error) => void; onCancel: () => void }) {
  const [q, setQ] = useState(row?.target_name ?? '');
  const [offset, setOffset] = useState(0);
  const targets = useResource(useCallback((signal: AbortSignal) => hrApi.executionTargets(configId, kind, q, offset, signal), [configId, kind, q, offset]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(onDenied);
  if (targets.error) return <Modal open title="明确映射到主库目标" footer={null} onCancel={onCancel}><ResourceState error={targets.error} reload={targets.reload} /></Modal>;
  return <Modal open title="明确映射到主库目标" footer={null} closable={!mutation.pending} keyboard={!mutation.pending} mask={{ closable: false }} onCancel={() => { if (!mutation.pending) onCancel(); }}>
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
    <Form layout="vertical" initialValues={{ target_id: row?.target_id, external_value: row?.external_value }} onFinish={(values: { target_id: number; external_value: string }) => {
      const target = targets.data?.items.find(item => item.id === values.target_id);
      if (!target || mutation.pending) return;
      void mutation.run(() => syncApi.saveApprovalMapping(configId, kind, { config_version: configVersion, target_id: target.id, target_version: target.version, expected_version: row?.version ?? null, external_value: values.external_value }), onSaved);
    }}>
      <Form.Item label="审批选项原文" name="external_value" rules={[{ required: true, whitespace: true }]}><Input maxLength={256} disabled={!!row || mutation.pending} /></Form.Item>
      <Form.Item label="本公司主库目标" name="target_id" rules={[{ required: true }]}><Select aria-label="本公司主库目标" showSearch filterOption={false} loading={targets.loading} disabled={mutation.pending} onSearch={value => { setQ(value); setOffset(0); }} options={(targets.data?.items ?? []).map(item => ({ value: item.id, label: item.name }))} /></Form.Item>
      <Space wrap><Button disabled={mutation.pending || offset === 0} onClick={() => setOffset(value => Math.max(0, value - 20))}>上一页目标</Button><Button disabled={mutation.pending || targets.loading || offset + 20 >= (targets.data?.total ?? 0)} onClick={() => setOffset(value => value + 20)}>下一页目标</Button></Space>
      <Space style={{ marginTop: 16 }}><Button type="primary" htmlType="submit" loading={mutation.pending} disabled={targets.loading || !targets.data?.items.length}>保存明确映射</Button><Button disabled={mutation.pending} onClick={onCancel}>取消</Button></Space>
    </Form>
  </Modal>;
}
