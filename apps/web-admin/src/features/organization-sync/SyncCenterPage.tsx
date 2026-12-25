import { useCallback, useEffect, useRef } from 'react';
import { EntityListPage, PageState } from '@mmos/ui';
import { Alert, Button, DatePicker, Empty, Flex, Select, Space, Table, Tabs, Typography } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { ApiError, type Capabilities } from '../projects/api';
import { canOperate, hasBusinessAccess } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { SyncSteps } from './SyncSteps';
import { SyncBatchDetail } from './SyncBatchDetail';
import { MappingEditor } from './MappingEditor';
import { syncApi } from './api';
import {
  formatFallbackSourceName,
  formatSyncSourceName,
  SYNC_CENTER_VIEW_CHANGED_EVENT,
} from './presentation';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ApprovalExecutionSettings } from '../hr/ApprovalExecutionSettings';
import { useBoundedPolling } from '../../shared/useBoundedPolling';
import { ControlledSearchInput } from '../../shared/navigation/ControlledSearchInput';
import { useClampPage, usePersistedState } from '../../shared/navigation/usePersistedState';

type SyncSection = 'directory' | 'records' | 'settings';
type SyncSettingsTab = 'mapping' | 'approvalMapping' | 'approval';
type DirectorySyncViewState = {
  section: SyncSection;
  settingsTab: SyncSettingsTab;
  batchId?: number;
  configId?: number;
  q: string;
  batchStatus?: string;
  createdDates: [string | null, string | null] | null;
  offset: number;
};

const DEFAULT_SYNC_VIEW: DirectorySyncViewState = {
  section: 'directory',
  settingsTab: 'mapping',
  batchId: undefined,
  configId: undefined,
  q: '',
  batchStatus: undefined,
  createdDates: null,
  offset: 0,
};

function normalizeSyncViewState(raw: unknown, fallback: DirectorySyncViewState): DirectorySyncViewState {
  if (!raw || typeof raw !== 'object') return fallback;
  const candidate = raw as Partial<DirectorySyncViewState>;
  const section: SyncSection =
    candidate.section === 'records' || candidate.section === 'settings' ? candidate.section : 'directory';
  const settingsTab: SyncSettingsTab =
    candidate.settingsTab === 'approvalMapping' || candidate.settingsTab === 'approval'
      ? candidate.settingsTab
      : 'mapping';
  const batchId =
    typeof candidate.batchId === 'number' && Number.isInteger(candidate.batchId) && candidate.batchId > 0
      ? candidate.batchId
      : undefined;
  const configId =
    typeof candidate.configId === 'number' && Number.isInteger(candidate.configId) && candidate.configId > 0
      ? candidate.configId
      : undefined;
  const offset =
    typeof candidate.offset === 'number' && Number.isInteger(candidate.offset) && candidate.offset >= 0
      ? candidate.offset
      : 0;
  const batchStatus = typeof candidate.batchStatus === 'string' && candidate.batchStatus ? candidate.batchStatus : undefined;
  const createdDates: [string | null, string | null] | null = (() => {
    if (!Array.isArray(candidate.createdDates) || candidate.createdDates.length !== 2) return null;
    const start = typeof candidate.createdDates[0] === 'string' && candidate.createdDates[0] ? candidate.createdDates[0] : null;
    const end = typeof candidate.createdDates[1] === 'string' && candidate.createdDates[1] ? candidate.createdDates[1] : null;
    return start || end ? [start, end] : null;
  })();
  return {
    section,
    settingsTab,
    batchId,
    configId,
    q: typeof candidate.q === 'string' ? candidate.q : '',
    batchStatus,
    createdDates,
    offset,
  };
}

const syncLayers = [
  ':scope > .erp-table-region > .sync-settings > .sync-settings-source',
  ':scope > .erp-table-region > .sync-settings > .ant-tabs > .ant-tabs-nav',
  ':scope > .erp-table-region > .sync-records > .sync-records-filter',
];

export function SyncCenterPage({ capabilities, navigate }: { capabilities: Capabilities; navigate: (path: string) => void }) {
  if (hasBusinessAccess(capabilities, 'integration.view_sync')) {
    return <DirectorySyncCenter capabilities={capabilities} navigate={navigate} />;
  }
  if (canOperate(capabilities, 'integration.configure_hr_approvals')) {
    return <EntityListPage title="人事审批自动生效" showHeader={false}><ApprovalExecutionSettings capabilities={capabilities} navigate={navigate} /></EntityListPage>;
  }
  return <PageState state="forbidden" />;
}

const batchStatusOptions = [
  { value: 'PENDING', label: '待读取' },
  { value: 'READING', label: '读取中' },
  { value: 'PREVIEW', label: '待确认' },
  { value: 'CONFIRMED', label: '已确认待执行' },
  { value: 'RUNNING', label: '导入中' },
  { value: 'SUCCEEDED', label: '全部成功' },
  { value: 'PARTIAL_FAILED', label: '部分失败' },
  { value: 'FAILED', label: '失败' },
  { value: 'CANCELLED', label: '已取消' },
];

function DirectorySyncCenter({ capabilities, navigate }: { capabilities: Capabilities; navigate: (path: string) => void }) {
  const configs = useResource(useCallback((signal: AbortSignal) => syncApi.configs(signal), []), { refreshOnPermissionsChanged: true });
  const [view, setView] = usePersistedState<DirectorySyncViewState>(
    'hr.directorySync',
    () => {
      const param = new URLSearchParams(window.location.search).get('section');
      const initialSection: SyncSection =
        param === 'records' || param === 'settings' ? param : DEFAULT_SYNC_VIEW.section;
      return { ...DEFAULT_SYNC_VIEW, section: initialSection };
    },
    {
      normalize: (raw, fallback) => {
        const normalized = normalizeSyncViewState(raw, fallback);
        const param = new URLSearchParams(window.location.search).get('section');
        if (param === 'records' || param === 'settings') {
          return { ...normalized, section: param };
        }
        return normalized;
      },
    },
  );
  const { configId, batchId, settingsTab, section, offset, q, batchStatus, createdDates } = view;
  useEffect(() => {
    const syncSectionFromUrl = () => {
      const param = new URLSearchParams(window.location.search).get('section');
      const nextSection: SyncSection =
        param === 'records' || param === 'settings' ? param : 'directory';
      setView(prev => (prev.section === nextSection ? prev : { ...prev, section: nextSection }));
    };
    window.addEventListener('popstate', syncSectionFromUrl);
    return () => window.removeEventListener('popstate', syncSectionFromUrl);
  }, [setView]);
  useEffect(() => {
    const url = new URL(window.location.href);
    const currentParam = url.searchParams.get('section');
    if (section === 'records' || section === 'settings') {
      if (currentParam !== section) {
        url.searchParams.set('section', section);
        window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`);
      }
      window.dispatchEvent(new Event(SYNC_CENTER_VIEW_CHANGED_EVENT));
    } else if (currentParam === 'records' || currentParam === 'settings') {
      url.searchParams.delete('section');
      window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`);
      window.dispatchEvent(new Event(SYNC_CENTER_VIEW_CHANGED_EVENT));
    }
    return () => {
      const leaveUrl = new URL(window.location.href);
      const leaveParam = leaveUrl.searchParams.get('section');
      if (leaveParam === 'records' || leaveParam === 'settings') {
        leaveUrl.searchParams.delete('section');
        window.history.replaceState(window.history.state, '', `${leaveUrl.pathname}${leaveUrl.search}${leaveUrl.hash}`);
        window.dispatchEvent(new Event(SYNC_CENTER_VIEW_CHANGED_EVENT));
      }
    };
  }, [section]);
  const createdFrom = createdDates?.[0] ?? undefined;
  const createdTo = createdDates?.[1] ?? undefined;
  const createdPickerValue: [Dayjs | null, Dayjs | null] | null = createdDates
    ? [createdDates[0] ? dayjs(createdDates[0]) : null, createdDates[1] ? dayjs(createdDates[1]) : null]
    : null;
  const batches = useResource(useCallback((signal: AbortSignal) => syncApi.batches(signal, offset, q, {
    ...(batchStatus ? { status: batchStatus } : {}),
    ...(createdFrom ? { created_from: createdFrom } : {}),
    ...(createdTo ? { created_to: createdTo } : {}),
  }), [offset, q, batchStatus, createdFrom, createdTo]), { refreshOnPermissionsChanged: true });
  const detail = useResource(useCallback((signal: AbortSignal) => batchId ? syncApi.batch(batchId, signal) : Promise.resolve(null), [batchId]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const handleClampBatchesPage = useCallback((nextPage: number) => {
    const nextOffset = (nextPage - 1) * 20;
    setView(prev => (prev.offset === nextOffset ? prev : { ...prev, offset: nextOffset }));
  }, [setView]);
  useClampPage(
    batches.data ? offset + batches.data.length : undefined,
    Math.floor(offset / 20) + 1,
    20,
    handleClampBatchesPage,
    section === 'records',
  );
  const { deny: denyConfigs } = configs;
  const { deny: denyBatches } = batches;
  const { deny: denyDetail } = detail;
  const deny = useCallback((error: Error) => { denyConfigs(error); denyBatches(error); denyDetail(error); }, [denyConfigs, denyBatches, denyDetail]);
  const deniedError = [configs.error, batches.error, detail.error].find(error => error instanceof ApiError && [401, 403, 404].includes(error.status));
  const mutation = useMutation(deny);
  const config = configs.data?.find(row => row.id === (configId ?? (configs.data?.length === 1 ? configs.data[0].id : undefined)));
  const nonce = useRef<{ basis: string; key: string } | undefined>(undefined);
  const currentBatch = detail.data?.id === batchId ? detail.data : undefined;
  const status = currentBatch?.status;
  const checkStatus = useBoundedPolling({ running: !!batchId && !deniedError && !!status && ['PENDING', 'READING', 'CONFIRMED', 'RUNNING'].includes(status), loading: detail.loading, error: detail.error, snapshot: currentBatch, queryKey: String(batchId ?? ''), reload: detail.reload, intervalMs: 2000 });
  const reload = () => { configs.reload(); batches.reload(); checkStatus(); };
  const previous = useRef<{ id: number; status: string } | undefined>(undefined);
  const { reload: reloadConfigs } = configs;
  const { reload: reloadBatches } = batches;
  useEffect(() => {
    if (!batchId || deniedError || (previous.current && previous.current.id !== batchId)) previous.current = undefined;
    if (!batchId || !status || deniedError) return;
    const old = previous.current;
    previous.current = { id: batchId, status };
    if (old?.id === batchId && ['PENDING', 'READING', 'CONFIRMED', 'RUNNING'].includes(old.status) && !['PENDING', 'READING', 'CONFIRMED', 'RUNNING'].includes(status)) {
      reloadConfigs(); reloadBatches();
    }
  }, [batchId, status, deniedError, reloadConfigs, reloadBatches]);
  const create = () => {
    if (!config) return;
    const basis = `${config.id}:${config.version}`;
    if (nonce.current?.basis !== basis) nonce.current = { basis, key: createIdempotencyKey() };
    void mutation.run(() => syncApi.preview({ config_id: config.id, config_version: config.version, idempotency_key: nonce.current!.key }), row => { nonce.current = undefined; setView(prev => ({ ...prev, batchId: row.id })); reload(); });
  };
  const canPreview = canOperate(capabilities, 'integration.preview_sync') && config?.can_request_preview;
  const sources = configs.data ?? [];
  const sourceName = (row: typeof sources[number]) => formatSyncSourceName(row);
  const source = sources.length === 1 ? <strong>{sourceName(sources[0])}</strong> :
    <Select aria-label="同步来源" placeholder="选择来源" value={config?.id} disabled={mutation.pending}
      onChange={value => setView(prev => ({ ...prev, configId: value, batchId: undefined }))} style={{ minWidth: 180, maxWidth: '100%' }}
      options={sources.map(row => ({ value: row.id, label: sourceName(row) }))} />;
  const detailConfig = sources.find(row => row.id === currentBatch?.config_id);
  const canConfigure = canOperate(capabilities, 'integration.configure_hr_approvals');
  const mapping = (approval: boolean) => config && <MappingEditor key={config.id} config={config} approval={approval}
    enabled={canOperate(capabilities, 'integration.manage_mapping') && config.can_manage_mapping} onChanged={reload} onDenied={deny} navigate={navigate} />;
  const settingsItems = [
    { key: 'mapping', label: '目录映射', children: mapping(false) },
    { key: 'approvalMapping', label: '审批映射', children: mapping(true) },
    ...(canConfigure ? [{
      key: 'approval',
      label: '人事审批自动生效',
      children: (
        <ApprovalExecutionSettings
          capabilities={capabilities}
          navigate={navigate}
          onOpenApprovalMappings={() => setView(prev => ({ ...prev, settingsTab: 'approvalMapping' }))}
        />
      ),
    }] : []),
  ];

  const activeSettings = settingsItems.some(row => row.key === settingsTab) ? settingsTab : 'mapping';
  const sectionTitle = section === 'records' ? '同步记录' : section === 'settings' ? '同步配置' : null;

  return <EntityListPage title="飞书同步中心" showHeader={false} stickyLayers={syncLayers}>
    <Flex justify={sectionTitle ? 'space-between' : 'flex-end'} align="center" wrap="wrap" gap={8} style={{ marginBottom: 12 }}>
      {sectionTitle && <Typography.Title level={4} style={{ margin: 0 }}>{sectionTitle}</Typography.Title>}
      <Space wrap>
        {section !== 'records' && <Button disabled={mutation.pending} onClick={() => setView(prev => ({ ...prev, section: 'records' }))}>同步记录</Button>}
        {section !== 'settings' && <Button aria-label="配置" disabled={mutation.pending} onClick={() => setView(prev => ({ ...prev, section: 'settings' }))}>配置</Button>}
        {section !== 'directory' && <Button onClick={() => { setView(prev => ({ ...prev, section: 'directory' })); if (batchId) checkStatus(); }}>返回流程</Button>}
      </Space>
    </Flex>
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
    {section === 'settings' && <Flex className="sync-settings" vertical gap="middle">
      {activeSettings !== 'approval' && !deniedError && sources.length > 0 && <Space wrap className="sync-settings-source">同步来源 {source}</Space>}
      <Tabs activeKey={activeSettings} onChange={key => setView(prev => ({ ...prev, settingsTab: key as SyncSettingsTab }))} destroyOnHidden items={settingsItems.map(tab => ({
        ...tab, children: tab.key === 'approval' ? tab.children : deniedError || !configs.data
          ? <ResourceState error={deniedError ?? configs.error} reload={reload} />
          : config ? tab.children : <Empty description={sources.length ? '请选择来源' : '暂无同步来源'} />,
      }))} />
    </Flex>}
    {section !== 'settings' && (deniedError ? <ResourceState error={deniedError} reload={reload} /> :
      section === 'records' ? <Flex className="sync-records" vertical gap="middle">
        <Space wrap className="sync-records-filter">
          <ControlledSearchInput
            aria-label="搜索同步批次"
            placeholder="搜索人员或部门"
            value={q}
            submitOnEmptyChange
            onSearch={value => setView(prev => ({ ...prev, q: value, offset: 0 }))}
            style={{ width: 260, maxWidth: '100%' }}
          />
          <Select
            allowClear
            aria-label="筛选同步状态"
            placeholder="同步状态"
            style={{ width: 150 }}
            value={batchStatus}
            onChange={value => setView(prev => ({ ...prev, batchStatus: value, offset: 0 }))}
            options={batchStatusOptions}
          />
          <DatePicker.RangePicker
            aria-label="筛选同步日期"
            allowEmpty={[true, true]}
            placeholder={['同步日期起', '同步日期止']}
            value={createdPickerValue}
            onChange={dates => setView(prev => ({
              ...prev,
              createdDates: dates && (dates[0] || dates[1])
                ? [dates[0]?.format('YYYY-MM-DD') ?? null, dates[1]?.format('YYYY-MM-DD') ?? null]
                : null,
              offset: 0,
            }))}
          />
          {(q || batchStatus || createdDates) && (
            <Button onClick={() => setView(prev => ({ ...prev, q: '', batchStatus: undefined, createdDates: null, offset: 0 }))}>重置</Button>
          )}
        </Space>
        {!batches.data ? <ResourceState error={batches.error} reload={batches.reload} /> : <>
          <Table sticky rowKey="id" dataSource={batches.data} pagination={false} scroll={{ x: 650 }} columns={[
            { title: '时间', dataIndex: 'created_at', render: formatDateTime },
            { title: '来源', render: (_, row) => { const match = sources.find(s => s.id === row.config_id); return match ? sourceName(match) : formatFallbackSourceName(row.tenant_key); } },
            { title: '可见条目', render: (_, row) => row.schema_version === 2 ? Object.values(row.summary ?? {}).reduce((sum, count) => sum + count, 0) : '—' },
            { title: '结果', dataIndex: 'status', render: value => <EnumTag domain="directoryBatch" value={value} /> },
            { title: '操作', render: (_, row) => <Button type="link" onClick={() => {
              setView(prev => ({ ...prev, batchId: row.id, configId: row.config_id ?? undefined, section: 'directory' })); if (batchId === row.id) checkStatus();
            }}>{row.schema_version === 2 && ['PENDING', 'READING', 'PREVIEW', 'CONFIRMED', 'RUNNING'].includes(row.status) ? '继续处理' : '查看结果'}</Button> },
          ]} />
          {(offset > 0 || batches.data.length === 20) && <Space><Button disabled={!offset} onClick={() => setView(prev => ({ ...prev, offset: Math.max(0, prev.offset - 20) }))}>上一页</Button>
            第 {offset / 20 + 1} 页<Button disabled={batches.data.length < 20} onClick={() => setView(prev => ({ ...prev, offset: prev.offset + 20 }))}>下一页</Button></Space>}
        </>}
      </Flex> : batchId ? <SyncBatchDetail key={batchId} batchId={batchId} batch={currentBatch} error={detail.error} retry={checkStatus}
        refreshing={detail.loading || configs.loading} config={detailConfig} capabilities={capabilities}
        onClose={() => setView(prev => ({ ...prev, batchId: undefined }))} onChanged={reload} onDenied={deny} navigate={navigate} /> :
        <Flex vertical gap="large"><SyncSteps current={0} />
          {!configs.data ? <ResourceState error={configs.error} reload={configs.reload} /> : sources.length === 0 ? <Empty description="暂无同步来源" /> :
            <Space wrap>同步来源 {source}
              {canOperate(capabilities, 'integration.preview_sync') && <Button type="primary" disabled={!canPreview || !config?.read_enabled} loading={mutation.pending} onClick={create}>生成预览</Button>}
            </Space>}
          {config && !config.read_enabled && <Alert type="info" title="飞书读取未开放" />}
        </Flex>)}
  </EntityListPage>;
}
