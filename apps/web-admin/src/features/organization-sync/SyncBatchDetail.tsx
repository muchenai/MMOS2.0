import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Descriptions, Flex, Popconfirm, Segmented, Space } from 'antd';
import { useStickyStack } from '@mmos/ui';
import type { Capabilities } from '../projects/api';
import { ApiError } from '../projects/api';
import { canOperate } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { syncApi, type SyncSchema } from './api';
import { SyncItemTable } from './SyncItemTable';
import { SyncSteps } from './SyncSteps';
import { AccountConfirmation } from './AccountConfirmation';
import { formatSyncSourceName } from './presentation';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { ControlledSearchInput } from '../../shared/navigation/ControlledSearchInput';
import { useClampPage, usePersistedEntityState } from '../../shared/navigation/usePersistedState';

const batchLayers = [":scope > .ant-flex > .sync-batch-filters, :scope > .ant-flex > details[open] > .sync-batch-filters"];

type BatchFilter = 'ALL' | 'CONFLICT' | 'FAILED';
type SyncBatchViewState = {
  page: number;
  q: string;
  selectedFilter?: BatchFilter;
};

const DEFAULT_BATCH_VIEW: SyncBatchViewState = { page: 1, q: '', selectedFilter: undefined };

function normalizeBatchView(raw: unknown, fallback: SyncBatchViewState): SyncBatchViewState {
  if (!raw || typeof raw !== 'object') return fallback;
  const candidate = raw as Partial<SyncBatchViewState>;
  const selectedFilter: BatchFilter | undefined =
    candidate.selectedFilter === 'ALL' || candidate.selectedFilter === 'CONFLICT' || candidate.selectedFilter === 'FAILED'
      ? candidate.selectedFilter
      : undefined;
  return {
    page: typeof candidate.page === 'number' && Number.isInteger(candidate.page) && candidate.page >= 1 ? candidate.page : 1,
    q: typeof candidate.q === 'string' ? candidate.q : '',
    selectedFilter,
  };
}

export function SyncBatchDetail({
  batchId: explicitBatchId,
  batch,
  config,
  capabilities,
  error,
  retry,
  refreshing = false,
  onClose,
  onChanged,
  onDenied,
  navigate,
}: {
  batchId?: number;
  batch?: SyncSchema['DirectoryBatchOut'] | null;
  config?: SyncSchema['SyncConfigurationOut'];
  capabilities: Capabilities;
  error?: Error;
  retry: () => void;
  refreshing?: boolean;
  onClose: () => void;
  onChanged: () => void;
  onDenied: (error: Error) => void;
  navigate: (path: string) => void;
}) {
  const batchSection = useRef<HTMLElement>(null);
  useStickyStack(batchSection, batch ? batchLayers : undefined);
  const [batchView, setBatchView, resetBatchView] = usePersistedEntityState<SyncBatchViewState>(
    'hr.directorySync.batch',
    explicitBatchId ?? batch?.id,
    DEFAULT_BATCH_VIEW,
    { normalize: normalizeBatchView },
  );
  const { page, q, selectedFilter } = batchView;
  const [preflight, setPreflight] = useState<SyncSchema['DirectoryPreflightOut']>();
  const filter = selectedFilter ?? (batch?.summary?.CONFLICT ? 'CONFLICT' : batch?.summary?.FAILED ? 'FAILED' : 'ALL');
  const can = (code: string) => canOperate(capabilities, code);
  const mutation = useMutation(onDenied);
  const nonce = useRef(createIdempotencyKey());
  const batchId = batch?.schema_version === 2 ? batch.id : undefined;
  const batchVersion = batch?.version;
  const itemBasis = useMemo(() => ({ id: batchId, version: batchVersion }), [batchId, batchVersion]);
  const items = useResource(useCallback(async (signal: AbortSignal) => itemBasis.id ? { ...await syncApi.items(itemBasis.id, signal, (page - 1) * 20, q, filter === 'ALL' ? {} : { status: filter }), basis: itemBasis, page, q, filter } : null, [itemBasis, page, q, filter]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const currentItems = items.data?.basis === itemBasis && items.data.page === page && items.data.q === q && items.data.filter === filter ? items.data : undefined;
  const handleClampPage = useCallback((nextPage: number) => {
    setBatchView(prev => (prev.page === nextPage ? prev : { ...prev, page: nextPage }));
  }, [setBatchView]);
  useClampPage(currentItems?.total, page, 20, handleClampPage);
  const currentPreflight = preflight?.version === batchVersion && preflight?.preview_digest === batch?.preview_digest ? preflight : undefined;
  useEffect(() => {
    if (items.error instanceof ApiError && [401, 403, 404].includes(items.error.status)) onDenied(items.error);
  }, [items.error, onDenied]);
  const conflict = mutation.error instanceof ApiError && mutation.error.status === 409;
  const invalidPreview = (!!config && batch?.status === 'PREVIEW' && batch.schema_version === 2 && config.version !== batch.config_version);
  const review = !!batch && !!currentItems && !items.loading && !refreshing && batch.schema_version === 2 && batch.status === 'PREVIEW' && can('integration.manage_mapping') && !!config?.can_manage_mapping && !!batch.preview_digest && !invalidPreview;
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
  if (!batch) return <ResourceState error={error} reload={retry} />;
  const preview = batch.schema_version === 2 && batch.status === 'PREVIEW';
  const imported = batch.schema_version === 2 && batch.status === 'SUCCEEDED';
  const accounts = imported && can('iam.provision_directory_accounts') && !!config?.can_provision_accounts;
  const failed = ['FAILED', 'PARTIAL_FAILED', 'CANCELLED'].includes(batch.status);
  const importStarted = !!batch.confirmed_at || ['CONFIRMED', 'RUNNING', 'PARTIAL_FAILED', 'SUCCEEDED'].includes(batch.status);
  const step = accounts ? 3 : importStarted || currentPreflight?.can_confirm ? 2 : 1;
  const busy = refreshing || items.loading || !currentItems || mutation.pending;
  const canCheck = preview && !!batch.preview_digest && can('integration.confirm_import') && config?.can_confirm_import && !invalidPreview;
  const reasons: Record<string, string> = {
    conflicts_unresolved: '还有冲突待处理', decisions_incomplete: '还有变更待核对', no_changes: '没有可导入的变更',
    confirm_permission_missing: '缺少确认权限', domain_permission_missing: '缺少资料写入权限', import_disabled: '资料导入未启用',
  };
  const hasBatchFilters = Boolean(q || selectedFilter !== undefined);
  const list = <>
    <Space wrap className="sync-batch-filters" style={{ width: '100%' }}>
      {(batch.summary?.CONFLICT || batch.summary?.FAILED || filter !== 'ALL') ? <Segmented aria-label="明细筛选" value={filter} onChange={value => setBatchView(prev => ({ ...prev, selectedFilter: value as BatchFilter, page: 1 }))}
        options={[{ label: '全部', value: 'ALL' }, ...(batch.summary?.CONFLICT || filter === 'CONFLICT' ? [{ label: `冲突 ${batch.summary?.CONFLICT ?? 0}`, value: 'CONFLICT' }] : []),
          ...(batch.summary?.FAILED || filter === 'FAILED' ? [{ label: `失败 ${batch.summary?.FAILED ?? 0}`, value: 'FAILED' }] : [])]} /> : null}
      <ControlledSearchInput
        aria-label="搜索目录明细"
        placeholder="搜索人员或部门"
        value={q}
        onSearch={value => setBatchView(prev => ({ ...prev, q: value, page: 1 }))}
      />
      {hasBatchFilters && <Button onClick={resetBatchView}>清除条件</Button>}
    </Space>
    {!currentItems ? <ResourceState error={items.error} reload={items.reload} /> :
      <SyncItemTable items={currentItems.items} total={currentItems.total} page={page} loading={mutation.pending}
        review={review && !conflict} onPage={nextPage => setBatchView(prev => ({ ...prev, page: nextPage }))} decide={decide} navigate={navigate} />}
  </>;
  return <section ref={batchSection} aria-label="同步流程"><Flex vertical gap="middle">
    <SyncSteps current={step} failed={failed} />
    <Space wrap>{config && <strong>{formatSyncSourceName(config)}</strong>}
      <EnumTag domain="directoryBatch" value={batch.status} />
      <Button onClick={() => { items.reload(); retry(); }} disabled={refreshing || items.loading || mutation.pending}>检查状态</Button>
      {!accounts && <Button disabled={mutation.pending} onClick={onClose}>返回来源</Button>}
    </Space>
    {mutation.error && <Alert type="error" showIcon title={conflict ? '确认依据已变化，请重新生成预览' : mutation.error.message} />}
    {batch.schema_version !== 2 && <Alert type="info" title="历史批次仅可查看" />}
    {invalidPreview && <Alert type="warning" title="配置已变化，请重新生成预览" />}
    {accounts && !refreshing && <AccountConfirmation key={batch.version} batchId={batch.id} version={batch.version ?? 1} onClose={onClose} onDenied={onDenied} />}
    {!imported && !currentPreflight?.can_confirm && batch.schema_version === 2 && list}
    {canCheck && <Space wrap>
      <Button type={currentPreflight?.can_confirm ? 'default' : 'primary'} disabled={busy || conflict} onClick={check}>导入检查</Button>
      {currentPreflight && !conflict && <Button type="primary" disabled={!currentPreflight.can_confirm || busy} loading={mutation.pending}
        onClick={() => void mutation.run(() => syncApi.confirm(batch.id, { expected_version: currentPreflight.version,
          preview_digest: currentPreflight.preview_digest, idempotency_key: nonce.current }), () => { setPreflight(undefined); onChanged(); })}>确认导入</Button>}
    </Space>}
    {currentPreflight?.blocked_reasons.length ? <Alert type="warning" title={currentPreflight.blocked_reasons.map(code => reasons[code] ?? code).join('、')} /> : null}
    {can('integration.confirm_import') && ['CONFIRMED', 'RUNNING', 'FAILED', 'PARTIAL_FAILED'].includes(batch.status) && batch.schema_version === 2 &&
      <Space><Popconfirm title="停止后将保留已导入资料" onConfirm={() => mutation.run(() => syncApi.cancel(batch.id, { expected_version: batch.version ?? 1 }), onChanged)}>
        <Button danger loading={mutation.pending}>停止批次</Button></Popconfirm></Space>}
    {(imported || currentPreflight?.can_confirm) && <details><summary>{imported ? '导入明细' : '已核差异'}</summary>{list}</details>}
    <details><summary>批次详情</summary><Descriptions size="small" items={[
      { key: 'id', label: '批次', children: batch.id }, { key: 'version', label: '版本', children: batch.version },
      { key: 'mode', label: '类型', children: <EnumTag domain="directoryMode" value={batch.mode} /> },
      ...(batch.error_code ? [{ key: 'error', label: '错误代码', children: batch.error_code }] : []),
    ]} /></details>
  </Flex></section>;
}
