import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Descriptions, Input, Modal, Popconfirm, Space, Tabs } from 'antd';
import type { Capabilities } from '../projects/api';
import { ApiError } from '../projects/api';
import { canOperate } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { syncApi, type SyncSchema } from './api';
import { SyncItemTable } from './SyncItemTable';
import { MappingEditor } from './MappingEditor';
import { AccountConfirmation } from './AccountConfirmation';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';

export function SyncBatchDetail({ batch, config, capabilities, error, retry, refreshing = false, onClose, onChanged, onDenied, navigate, section = 'directory' }: { batch?: SyncSchema['DirectoryBatchOut'] | null; config?: SyncSchema['SyncConfigurationOut']; capabilities: Capabilities; error?: Error; retry: () => void; refreshing?: boolean; onClose: () => void; onChanged: () => void; onDenied: (error: Error) => void; navigate: (path: string) => void; section?: 'directory' | 'accounts' }) {
  const [page, setPage] = useState(1);
  const [q, setQ] = useState('');
  const [preflight, setPreflight] = useState<SyncSchema['DirectoryPreflightOut']>();
  const [stale, setStale] = useState(false);
  const can = (code: string) => canOperate(capabilities, code);
  const mutation = useMutation(onDenied);
  const nonce = useRef(createIdempotencyKey());
  const batchId = batch?.id;
  const batchVersion = batch?.version;
  const itemBasis = useMemo(() => ({ id: batchId, version: batchVersion }), [batchId, batchVersion]);
  const items = useResource(useCallback(async (signal: AbortSignal) => itemBasis.id ? { ...await syncApi.items(itemBasis.id, signal, (page - 1) * 20, q), basis: itemBasis, page, q } : null, [itemBasis, page, q]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const currentItems = items.data?.basis === itemBasis && items.data.page === page && items.data.q === q ? items.data : undefined;
  const currentPreflight = preflight?.version === batchVersion && preflight?.preview_digest === batch?.preview_digest ? preflight : undefined;
  useEffect(() => {
    if (items.error instanceof ApiError && [401, 403, 404].includes(items.error.status)) onDenied(items.error);
  }, [items.error, onDenied]);
  const conflict = mutation.error instanceof ApiError && mutation.error.status === 409;
  const invalidPreview = stale || (!!config && batch?.status === 'PREVIEW' && batch.schema_version === 2 && config.version !== batch.config_version);
  const review = !!batch && !!currentItems && !items.loading && !refreshing && batch.schema_version === 2 && batch.status === 'PREVIEW' && can('integration.manage_mapping') && !!config?.can_manage_mapping && !invalidPreview;
  const decide = (item: SyncSchema['SyncItemOut'], decision: 'APPLY' | 'KEEP' | 'SKIP') => {
    if (!batch || !batch.preview_digest) return;
    setPreflight(undefined);
    void mutation.run(() => syncApi.decide(batch.id, item.id, { expected_version: batch.version ?? 1, item_version: item.version, preview_digest: batch.preview_digest!, decision }), () => onChanged());
  };
  const check = () => {
    if (!batch?.preview_digest) return;
    setPreflight(undefined);
    void mutation.run(() => syncApi.preflight(batch.id, { expected_version: batch.version ?? 1, preview_digest: batch.preview_digest! }), setPreflight);
  };
  return <Modal open title={batch ? `同步批次 #${batch.id}` : '读取同步批次'} width="min(1200px, 96vw)" footer={null} onCancel={onClose} destroyOnHidden>
    {mutation.error && <Alert type="error" showIcon title={conflict ? '确认依据已变化，请重新生成目录预览；没有自动重试或覆盖。' : mutation.error.message} />}
    {!batch ? <ResourceState error={error} reload={retry} /> : <>
      <Button onClick={() => { items.reload(); retry(); }} disabled={refreshing || items.loading || mutation.pending}>检查最新状态</Button>
      <Descriptions size="small" column={2} items={[
        { key: 'status', label: '状态', children: <EnumTag domain="directoryBatch" value={batch.status} /> },
        { key: 'mode', label: '类型', children: <EnumTag domain="directoryMode" value={batch.mode} /> },
        { key: 'version', label: '版本', children: batch.version },
        { key: 'error', label: '错误提示', children: batch.error_code || '—' },
      ]} />
      {batch.schema_version !== 2 && <Alert type="warning" title="历史批次仅查看安全元数据，不提供旧 JSON 编辑或执行入口。" />}
      {invalidPreview && <Alert type="warning" title="映射或配置已变化，请重新生成目录预览；本批确认已关闭。" />}
      <Tabs items={[
        ...(section === 'directory' ? [{ key: 'items', label: '目录差异', children: <><Input.Search aria-label="搜索目录明细" placeholder="搜索人员、部门或外部编号" onSearch={value => { setQ(value); setPage(1); }} />{!currentItems ? <ResourceState error={items.error} reload={items.reload} /> : <SyncItemTable items={currentItems.items} total={currentItems.total} page={page} loading={mutation.pending} review={review && !conflict} onPage={setPage} decide={decide} navigate={navigate} />}
          {batch.schema_version === 2 && batch.status === 'PREVIEW' && can('integration.confirm_import') && config?.can_confirm_import && !invalidPreview && <Space wrap><Button loading={mutation.pending} disabled={conflict || mutation.pending || refreshing || items.loading || !currentItems} onClick={check}>检查导入准备</Button>{currentPreflight && !conflict && <Button type="primary" disabled={!currentPreflight.can_confirm || mutation.pending || refreshing || items.loading || !currentItems} loading={mutation.pending} onClick={() => void mutation.run(() => syncApi.confirm(batch.id, { expected_version: currentPreflight.version, preview_digest: currentPreflight.preview_digest, idempotency_key: nonce.current }), onChanged)}>确认业务导入</Button>}</Space>}
          {currentPreflight?.blocked_reasons.length ? <Alert type="warning" title={`暂不能确认：${currentPreflight.blocked_reasons.join('、')}`} /> : null}
          {can('integration.confirm_import') && ['CONFIRMED', 'RUNNING', 'FAILED', 'PARTIAL_FAILED'].includes(batch.status) && batch.schema_version === 2 && <Popconfirm title="停止未完成批次？已成功导入的数据不会删除。" onConfirm={() => mutation.run(() => syncApi.cancel(batch.id, { expected_version: batch.version ?? 1 }), onChanged)}><Button danger loading={mutation.pending}>取消未完成批次</Button></Popconfirm>}
        </> }] : []),
        ...(section === 'directory' && config ? [{ key: 'mappings', label: '稳定映射', children: <MappingEditor config={config} enabled={can('integration.manage_mapping') && config.can_manage_mapping} onChanged={() => { setStale(true); setPreflight(undefined); onChanged(); }} onDenied={onDenied} /> }] : []),
        ...(section === 'accounts' && batch.schema_version === 2 && batch.status === 'SUCCEEDED' && can('iam.provision_directory_accounts') ? [{ key: 'accounts', label: '独立账号', children: <AccountConfirmation batchId={batch.id} version={batch.version ?? 1} enabled={!!config?.can_provision_accounts} onDenied={onDenied} /> }] : []),
      ]} />
    </>}
  </Modal>;
}
