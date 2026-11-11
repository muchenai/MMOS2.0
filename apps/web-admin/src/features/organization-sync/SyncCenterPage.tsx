import { useCallback, useEffect, useRef, useState } from 'react';
import { EntityListPage, FilterPanel, clickableRow } from '@mmos/ui';
import { Alert, Button, Empty, Input, Modal, Select, Space, Table, Tabs } from 'antd';
import { ApiError, type Capabilities } from '../projects/api';
import { canOperate, hasBusinessAccess } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { SyncBatchDetail } from './SyncBatchDetail';
import { MappingEditor } from './MappingEditor';
import { syncApi } from './api';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ApprovalExecutionSettings } from '../hr/ApprovalExecutionSettings';
import { useBoundedPolling } from '../../shared/useBoundedPolling';

export function SyncCenterPage({ capabilities, navigate }: { capabilities: Capabilities; navigate: (path: string) => void }) {
  const [area, setArea] = useState('directory');
  const canConfigure = canOperate(capabilities, 'integration.configure_hr_approvals');
  const canDirectory = hasBusinessAccess(capabilities, 'integration.view_sync');
  const selected = canDirectory ? area : 'approval';
  return <>
    {canConfigure && <Tabs activeKey={selected} onChange={setArea} items={[...(canDirectory ? [{ key: 'directory', label: '通讯录同步' }] : []), { key: 'approval', label: '人事审批自动生效' }]} />}
    {selected === 'approval' && canConfigure ? <ApprovalExecutionSettings capabilities={capabilities} /> : canDirectory ? <DirectorySyncCenter capabilities={capabilities} navigate={navigate} /> : <Alert type="info" title="当前账号无权访问同步配置。" />}
  </>;
}

function DirectorySyncCenter({ capabilities, navigate }: { capabilities: Capabilities; navigate: (path: string) => void }) {
  const configs = useResource(useCallback((signal: AbortSignal) => syncApi.configs(signal), []), { refreshOnPermissionsChanged: true });
  const [configId, setConfigId] = useState<number>();
  const [batchId, setBatchId] = useState<number>();
  const [showApprovalMappings, setShowApprovalMappings] = useState(false);
  const [section, setSection] = useState('directory');
  const [offset, setOffset] = useState(0);
  const [q, setQ] = useState('');
  const batches = useResource(useCallback((signal: AbortSignal) => syncApi.batches(signal, offset, q), [offset, q]), { refreshOnPermissionsChanged: true });
  const detail = useResource(useCallback((signal: AbortSignal) => batchId ? syncApi.batch(batchId, signal) : Promise.resolve(null), [batchId]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const { deny: denyConfigs } = configs;
  const { deny: denyBatches } = batches;
  const { deny: denyDetail } = detail;
  const deny = useCallback((error: Error) => { denyConfigs(error); denyBatches(error); denyDetail(error); }, [denyConfigs, denyBatches, denyDetail]);
  const accessLost = [configs.error, batches.error, detail.error].some(error => error instanceof ApiError && [401, 403, 404].includes(error.status));
  const mutation = useMutation(deny);
  const config = configs.data?.find(row => row.id === (configId ?? configs.data?.[0]?.id));
  const nonce = useRef<{ basis: string; key: string } | undefined>(undefined);
  const currentBatch = detail.data?.id === batchId && (section !== 'accounts' || !detail.loading) ? detail.data : undefined;
  const status = currentBatch?.status;
  const checkStatus = useBoundedPolling({ running: !!batchId && !accessLost && !!status && ['PENDING', 'READING', 'CONFIRMED', 'RUNNING'].includes(status), loading: detail.loading, error: detail.error, snapshot: currentBatch, queryKey: String(batchId ?? ''), reload: detail.reload, intervalMs: 2000 });
  const reload = () => { configs.reload(); batches.reload(); checkStatus(); };
  const previous = useRef<{ id: number; status: string } | undefined>(undefined);
  const { reload: reloadConfigs } = configs;
  const { reload: reloadBatches } = batches;
  useEffect(() => {
    if (!batchId || accessLost || (previous.current && previous.current.id !== batchId)) previous.current = undefined;
    if (!batchId || !status || accessLost) return;
    const old = previous.current;
    previous.current = { id: batchId, status };
    if (old?.id === batchId && ['PENDING', 'READING', 'CONFIRMED', 'RUNNING'].includes(old.status) && !['PENDING', 'READING', 'CONFIRMED', 'RUNNING'].includes(status)) {
      reloadConfigs(); reloadBatches();
    }
  }, [batchId, status, accessLost, reloadConfigs, reloadBatches]);
  const create = () => {
    if (!config) return;
    const basis = `${config.id}:${config.version}`;
    if (nonce.current?.basis !== basis) nonce.current = { basis, key: createIdempotencyKey() };
    void mutation.run(() => syncApi.preview({ config_id: config.id, config_version: config.version, idempotency_key: nonce.current!.key }), row => { nonce.current = undefined; setBatchId(row.id); reload(); });
  };
  const canPreview = canOperate(capabilities, 'integration.preview_sync') && config?.can_request_preview;
  return <EntityListPage title="飞书同步中心" description="先预览差异，再确认业务导入；账号开通独立确认。" actions={section === 'directory' && canOperate(capabilities, 'integration.preview_sync') && <Button type="primary" disabled={!canPreview} loading={mutation.pending} onClick={create}>生成目录预览</Button>} filters={<FilterPanel><Select aria-label="飞书同步配置" value={config?.id} onChange={value => { setConfigId(value); setBatchId(undefined); setShowApprovalMappings(false); }} style={{ minWidth: 220 }} options={(configs.data ?? []).map(row => ({ value: row.id, label: `${row.company_name} · ${row.tenant_name || row.tenant_key}` }))} />{section !== 'mapping' && <Input.Search aria-label="搜索同步批次" placeholder="搜索人员、部门或外部编号" onSearch={value => { setQ(value); setOffset(0); }} />}</FilterPanel>}>
    <Tabs activeKey={section} onChange={value => { setSection(value); setBatchId(undefined); setShowApprovalMappings(false); setOffset(0); }} items={[{ key: 'directory', label: '目录导入' }, { key: 'accounts', label: '账号开通' }, { key: 'mapping', label: '映射与配置' }]} />
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
    {configs.error || !configs.data ? <ResourceState error={configs.error} reload={configs.reload} /> : !configs.data.length ? <Empty description="尚无已核实的同步配置，请按升级说明完成公司及飞书配置初始化。" /> : <>
      <Alert type="info" showIcon title={config?.authority_mode === 'ERP' ? 'ERP 为数据权威源；飞书差异需明确接受，不会自动覆盖。' : '首次导入待确认；未完成批次不会切换数据权威源。'} description={!config?.read_enabled ? '飞书读取尚未开放。' : '导入不会自动开通账号；没有出现在通讯录中的人员不会被自动离职。'} />
      {section === 'mapping' && config && <><Button onClick={() => setShowApprovalMappings(true)}>审批选项映射</Button><MappingEditor key={`directory:${config.id}`} config={config} enabled={canOperate(capabilities, 'integration.manage_mapping') && config.can_manage_mapping} onChanged={reload} onDenied={deny} /></>}
      {section === 'accounts' && !canOperate(capabilities, 'iam.provision_directory_accounts') && <Alert type="info" title="当前账号没有独立账号开通权限。" />}
      {section !== 'mapping' && (section !== 'accounts' || canOperate(capabilities, 'iam.provision_directory_accounts')) && (!batches.data ? <ResourceState error={batches.error} reload={batches.reload} /> : <><Table bordered rowKey="id" dataSource={section === 'accounts' ? batches.data.filter(row => row.status === 'SUCCEEDED' && row.schema_version === 2) : batches.data} pagination={false} scroll={{ x: 720 }} onRow={row => clickableRow(() => { setBatchId(row.id); if (row.config_id) setConfigId(row.config_id); })} columns={[
        { title: '批次', dataIndex: 'id' }, { title: '创建时间', dataIndex: 'created_at', render: formatDateTime },
        { title: '类型', dataIndex: 'mode', render: value => <EnumTag domain="directoryMode" value={value} /> },
        { title: '状态', dataIndex: 'status', render: value => <EnumTag domain="directoryBatch" value={value} /> },
        { title: '操作', render: (_, row) => <Button type="link" onClick={() => { setBatchId(row.id); if (row.config_id) setConfigId(row.config_id); }}>{section === 'accounts' ? '查看账号开通' : '查看批次'}</Button> },
      ]} /><Space><Button disabled={offset === 0} onClick={() => setOffset(value => Math.max(0, value - 20))}>上一页批次</Button><span>第 {offset / 20 + 1} 页</span><Button disabled={batches.data.length < 20} onClick={() => setOffset(value => value + 20)}>下一页批次</Button></Space></>)}
    </>}
    {!accessLost && batchId && <SyncBatchDetail key={section === 'accounts' ? `${section}:${batchId}:${currentBatch?.version ?? 'loading'}` : `${section}:${batchId}`} section={section === 'accounts' ? 'accounts' : 'directory'} batch={currentBatch} error={detail.error} retry={checkStatus} refreshing={detail.loading} config={config} capabilities={capabilities} onClose={() => setBatchId(undefined)} onChanged={reload} onDenied={deny} navigate={navigate} />}
    {!accessLost && config && showApprovalMappings && <Modal open title="岗位变动审批选项映射" width={860} footer={null} onCancel={() => setShowApprovalMappings(false)} destroyOnHidden><MappingEditor key={`approval:${config.id}`} approval config={config} enabled={canOperate(capabilities, 'integration.manage_mapping') && config.can_manage_mapping} onChanged={reload} onDenied={deny} /></Modal>}
  </EntityListPage>;
}
