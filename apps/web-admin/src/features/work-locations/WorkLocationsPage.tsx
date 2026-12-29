import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Checkbox, DatePicker, Form, Input, Modal, Select, Space, Table, Tag } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { erpApi } from '../../shared/api/client';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { ApiError, result, type Capabilities, type Schema } from '../projects/api';
import { hasBusinessAccess } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { ControlledSearchInput } from '../../shared/navigation/ControlledSearchInput';
import { useClampPage, usePersistedState } from '../../shared/navigation/usePersistedState';

type WorkLocationsFilters = {
  search: string;
  statusFilter?: Location['status'];
  selectableFilter?: boolean;
  page: number;
};
const DEFAULT_WORK_LOCATIONS_FILTERS: WorkLocationsFilters = { search: '', page: 1 };

// 使用后端生成的类型，字段变化时由TypeScript帮助发现前后端不一致。
type Location = Schema['WorkLocationOut'];
type LocationInput = Omit<Schema['WorkLocationCreate'], 'idempotency_key'>;
type Values = Omit<LocationInput, 'valid_from' | 'valid_until'> & {
  valid_from?: Dayjs;
  valid_until?: Dayjs;
};
const statuses = [
  { value: 'IN_USE', label: '在用' },
  { value: 'PREPARING', label: '筹备' },
  { value: 'ABANDONED', label: '弃用' },
];
const modes = [
  { value: 'DATE_RANGE', label: '时间段' },
  { value: 'ALWAYS_ENABLED', label: '永久启用' },
  { value: 'ALWAYS_DISABLED', label: '永久停用' },
];
const statusColors: Record<string, string> = {
  IN_USE: 'green',
  PREPARING: 'blue',
  ABANDONED: 'default',
};
const statusLabel = (value: string) => statuses.find(item => item.value === value)?.label ?? '需核对';
const modeLabel = (value: string) => modes.find(item => item.value === value)?.label ?? '需核对';

export function WorkLocationsPage({
  capabilities,
  embedded = false,
  refreshSignal,
  onLoadingChange,
}: {
  capabilities: Capabilities;
  embedded?: boolean;
  refreshSignal?: number;
  onLoadingChange?: (loading: boolean) => void;
}) {
  // 页面权限只控制入口；实际读写仍由后端再次校验，未授权时不发送查询。
  if (!hasBusinessAccess(capabilities, 'organization.view_work_locations')) {
    return <Alert type="warning" title="无工作地点查看权限" />;
  }
  return <WorkLocationsContent capabilities={capabilities} embedded={embedded} refreshSignal={refreshSignal} onLoadingChange={onLoadingChange} />;
}

function WorkLocationsContent({
  capabilities,
  embedded,
  refreshSignal,
  onLoadingChange,
}: {
  capabilities: Capabilities;
  embedded: boolean;
  refreshSignal?: number;
  onLoadingChange?: (loading: boolean) => void;
}) {
  const canCreate = hasBusinessAccess(capabilities, 'organization.create_work_location');
  // 删除独立授权：能编辑不代表能删除。
  const canDelete = hasBusinessAccess(capabilities, 'organization.delete_work_location');
  const canEdit = hasBusinessAccess(capabilities, 'organization.edit_work_location');
  const state = useResource(useCallback((signal: AbortSignal) => result(
    erpApi.GET('/api/v1/organization/work-locations', { signal }),
  ), []), {
    // 普通刷新失败保留最后可信列表；401/403/404仍由公共Hook清空数据。
    preserveDataOnReload: true,
    preserveDataOnError: true,
    refreshOnPermissionsChanged: true,
  });
  const { reload, loading } = state;
  const lastSignal = useRef(refreshSignal);
  useEffect(() => {
    if (refreshSignal !== undefined && refreshSignal !== lastSignal.current) {
      lastSignal.current = refreshSignal;
      reload();
    }
  }, [refreshSignal, reload]);
  useEffect(() => {
    onLoadingChange?.(loading);
  }, [loading, onLoadingChange]);
  const [editor, setEditor] = useState<{ row?: Location }>();
  const [filters, setFilters, resetFilters] = usePersistedState<WorkLocationsFilters>(
    'org.workLocations',
    DEFAULT_WORK_LOCATIONS_FILTERS,
    {
      normalize: (raw, fallback) => {
        if (!raw || typeof raw !== 'object') return fallback;
        const candidate = raw as Partial<WorkLocationsFilters>;
        return {
          search: typeof candidate.search === 'string' ? candidate.search : '',
          statusFilter: candidate.statusFilter && statuses.some(s => s.value === candidate.statusFilter) ? candidate.statusFilter : undefined,
          selectableFilter: typeof candidate.selectableFilter === 'boolean' ? candidate.selectableFilter : undefined,
          page: typeof candidate.page === 'number' && Number.isInteger(candidate.page) && candidate.page >= 1 ? candidate.page : 1,
        };
      },
    },
  );
  const { search, statusFilter, selectableFilter, page } = filters;
  const [deleting, setDeleting] = useState<Location>();
  // 一旦撤权或列表失效，关闭删除确认，不能继续使用旧权限。
  if (deleting && (!state.data || !canDelete)) setDeleting(undefined);
  // 权限撤销或读取被拒绝时关闭表单，恢复权限后也不复活旧编辑内容。
  if (editor && (!state.data || !(editor.row ? canEdit : canCreate))) setEditor(undefined);
  // 搜索只过滤已获授权的列表，不改变服务器的数据访问范围。
  const term = search.trim().toLowerCase();
  const hasFilters = Boolean(term || statusFilter || selectableFilter !== undefined);
  const items = state.data?.items.filter(row =>
    (!term || row.name.toLowerCase().includes(term) || row.code.toLowerCase().includes(term)) &&
    (!statusFilter || row.status === statusFilter) &&
    (selectableFilter === undefined || row.selectable === selectableFilter)
  ) ?? [];
  const handleClampPage = useCallback((nextPage: number) => {
    setFilters(prev => (prev.page === nextPage ? prev : { ...prev, page: nextPage }));
  }, [setFilters]);
  useClampPage(state.data ? items.length : undefined, page, 10, handleClampPage);
  return <Space orientation="vertical" size="middle" style={{ width: '100%' }}>
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
      <Space wrap>
        <ControlledSearchInput
          aria-label="搜索工作地点"
          placeholder="地点名称或编号"
          value={search}
          submitOnEmptyChange
          onSearch={nextSearch => setFilters(prev => ({ ...prev, search: nextSearch, page: 1 }))}
        />
        <Select
          aria-label="筛选工作地点状态"
          placeholder="状态"
          allowClear
          style={{ width: 120 }}
          value={statusFilter}
          onChange={nextStatus => setFilters(prev => ({ ...prev, statusFilter: nextStatus, page: 1 }))}
          options={statuses}
        />
        <Select
          aria-label="筛选当前可选"
          placeholder="当前可选"
          allowClear
          style={{ width: 120 }}
          value={selectableFilter}
          onChange={nextSelectable => setFilters(prev => ({ ...prev, selectableFilter: nextSelectable, page: 1 }))}
          options={[{ value: true, label: '可选' }, { value: false, label: '不可选' }]}
        />
        {hasFilters && <Button onClick={resetFilters}>重置</Button>}
      </Space>
      <Space wrap>
        {!embedded && <Button aria-label="刷新列表" loading={state.loading} onClick={state.reload}>刷新列表</Button>}
        {canCreate && <Button type="primary" disabled={state.loading || !!state.error} onClick={() => setEditor({})}>新增地点</Button>}
      </Space>
    </div>
    {state.error && state.data && <Alert type="error" title="地点更新失败，保留上次读取结果" action={<Button onClick={state.reload}>重试</Button>} />}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<Location>
      rowKey="id" dataSource={items} scroll={{ x: 1118 }} pagination={{ current: page, pageSize: 10, showSizeChanger: false, onChange: nextPage => setFilters(prev => ({ ...prev, page: nextPage })) }} columns={[
        { title: '编号', dataIndex: 'code', width: 100, ellipsis: true },
        { title: '工作地点', dataIndex: 'name', width: 116, ellipsis: true },
        { title: '地址', dataIndex: 'address', width: 140, ellipsis: true },
        { title: '状态', dataIndex: 'status', width: 84, render: (value: string) => <Tag color={statusColors[value] ?? 'default'}>{statusLabel(value)}</Tag> },
        { title: '有效性', dataIndex: 'validity_mode', width: 84, render: modeLabel },
        { title: '启用时间', dataIndex: 'valid_from', width: 102, render: value => value ?? '—' },
        { title: '截止日期', dataIndex: 'valid_until', width: 102, render: value => value ?? '—' },
        { title: '来源编号', dataIndex: 'source_code', width: 96, ellipsis: true, render: value => value || '—' },
        { title: '变更后工作地点', dataIndex: 'source_changed_location', width: 112, ellipsis: true, render: value => value || '—' },
        { title: '当前可选', dataIndex: 'selectable', width: 78, render: value => <Tag color={value ? 'green' : 'default'}>{value ? '可选' : '不可选'}</Tag> },
        { title: '操作', width: 116, fixed: 'right', render: (_, row) => <Space size={4}>
          {canEdit && <Button size="small" type="link" disabled={state.loading || !!state.error} onClick={() => setEditor({ row })}>编辑</Button>}
          {canDelete && <Button size="small" type="link" danger disabled={state.loading || !!state.error} onClick={() => { setDeleting(row); }}>删除</Button>}
        </Space> },
      ]}
    />}
    {deleting && canDelete && state.data && <DeleteLocationDialog row={deleting}
      blocked={state.loading || !!state.error}
      onClose={() => setDeleting(undefined)}
      onSaved={() => { setDeleting(undefined); state.reload(); }}
      onDenied={error => { setDeleting(undefined); state.deny(error); }} />}
    {editor && state.data && (editor.row ? canEdit : canCreate) && <LocationEditor
      row={editor.row}
      onClose={() => setEditor(undefined)}
      onSaved={() => { setEditor(undefined); state.reload(); }}
      onDenied={error => { setEditor(undefined); state.deny(error); }}
    />}
  </Space>;
}

function LocationEditor({ row, onClose, onSaved, onDenied }: {
  row?: Location;
  onClose: () => void;
  onSaved: () => void;
  onDenied: (error: Error) => void;
}) {
  const [form] = Form.useForm<Values>();
  const mode = Form.useWatch('validity_mode', form);
  // 同一新增表单重试沿用请求编号，避免响应丢失时再次创建地点。
  const [requestKey] = useState(createIdempotencyKey);
  // 记住用户已确认的版本；网络失败后重试不能退回打开表单时的旧版本。
  const confirmedVersion = useRef(row?.version);
  const [latest, setLatest] = useState<Location>();
  const [reviewed, setReviewed] = useState(false);
  const mutation = useMutation(onDenied);
  const recovery = useMutation(onDenied);
  const conflict = !!row && mutation.error instanceof ApiError && mutation.error.status === 409;
  const busy = mutation.pending || recovery.pending;
  const recoveryRequired = conflict && (!latest || !reviewed);

  function readLatest() {
    if (!row) return;
    setLatest(undefined);
    setReviewed(false);
    void recovery.run(async () => {
      const data = await result(erpApi.GET('/api/v1/organization/work-locations'));
      const current = data.items.find(item => item.id === row.id);
      if (!current) throw new ApiError(404, '地点不存在或已无查看权限');
      return current;
    }, setLatest);
  }

  return <Modal open title={row ? '编辑工作地点' : '新增工作地点'} footer={null} onCancel={() => { if (!busy) onClose(); }}>
    <Form form={form} layout="vertical" initialValues={row ? {
      ...row,
      valid_from: row.valid_from ? dayjs(row.valid_from) : undefined,
      valid_until: row.valid_until ? dayjs(row.valid_until) : undefined,
    } : { address: '' }} onFinish={(values: Values) => {
      if (busy || recoveryRequired) return;
      void mutation.run(async () => {
        // 日期控件存的是日期对象，发给接口前转换为年-月-日字符串。
        const body: LocationInput = {
          name: values.name, address: values.address ?? '', status: values.status,
          validity_mode: values.validity_mode,
          // 切换到永久模式时保留日期草稿，提交时只发送当前模式所需字段。
          valid_from: values.validity_mode === 'DATE_RANGE' ? values.valid_from?.format('YYYY-MM-DD') ?? null : null,
          valid_until: values.validity_mode === 'DATE_RANGE' ? values.valid_until?.format('YYYY-MM-DD') ?? null : null,
        };
        if (row) {
          const version = latest?.version ?? confirmedVersion.current ?? row.version;
          confirmedVersion.current = version;
          // 每次提交后重新要求核对下一次冲突，不能反复使用过期的确认。
          setLatest(undefined);
          setReviewed(false);
          return result(erpApi.PUT('/api/v1/organization/work-locations/{location_id}', {
            params: { path: { location_id: row.id } }, body: { ...body, expected_version: version },
          }));
        }
        return result(erpApi.POST('/api/v1/organization/work-locations', { body: { ...body, idempotency_key: requestKey } }));
      }, onSaved);
    }}>
      {row && <Alert type="info" title={`来源编号：${row.source_code || '无'}；变更后工作地点：${row.source_changed_location || '无'}`} description="来源字段仅供核对，不会自动搬迁人员或修改历史。" />}
      <Form.Item name="name" label="工作地点名称" rules={[{ required: true, whitespace: true }]}><Input maxLength={128} placeholder="请输入工作地点名称" disabled={busy} /></Form.Item>
      <Form.Item name="address" label="地址"><Input.TextArea maxLength={1000} placeholder="选填，请输入详细地址" disabled={busy} /></Form.Item>
      <Form.Item name="status" label="状态" rules={[{ required: true, message: '请选择状态' }]}><Select aria-label="状态" placeholder="请选择状态" options={statuses} disabled={busy} /></Form.Item>
      <Form.Item name="validity_mode" label="有效性模式" rules={[{ required: true, message: '请选择有效性模式' }]}><Select aria-label="有效性模式" placeholder="请选择有效性模式" options={modes} disabled={busy} /></Form.Item>
      {mode === 'DATE_RANGE' && <>
        <Form.Item name="valid_from" label="启用时间" rules={[{ required: true, message: '请选择启用时间' }]}><DatePicker style={{ width: '100%' }} placeholder="请选择启用时间" disabled={busy} /></Form.Item>
        <Form.Item name="valid_until" label="截止日期" dependencies={['valid_from']} rules={[
          { required: true, message: '请选择截止日期' },
          { validator: (_, value: Dayjs | undefined) => !value || !form.getFieldValue('valid_from') || !value.isBefore(form.getFieldValue('valid_from'), 'day') ? Promise.resolve() : Promise.reject(new Error('截止日期不能早于启用时间')) },
        ]}><DatePicker style={{ width: '100%' }} placeholder="请选择截止日期" disabled={busy} /></Form.Item>
      </>}
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
      {conflict && <Space orientation="vertical" style={{ width: '100%' }}>
        <Button loading={recovery.pending} disabled={mutation.pending} onClick={readLatest}>读取最新资料</Button>
        {recovery.error && <Alert type="error" title={recovery.error.message} />}
        {latest && <>
          {/* 只展示最新值，不静默覆盖草稿；用户核对全部字段后才能使用最新版本保存。 */}
          <Alert type="warning" title="最新资料" description={<>
            <div>名称：{latest.name}</div><div>地址：{latest.address || '—'}</div>
            <div>状态：{statusLabel(latest.status)}；有效性：{modeLabel(latest.validity_mode)}</div>
            <div>启用时间：{latest.valid_from ?? '—'}；截止日期：{latest.valid_until ?? '—'}</div>
            <div>保存将使用当前表单内容，请先核对上述差异。</div>
          </>} />
          <Checkbox checked={reviewed} onChange={event => setReviewed(event.target.checked)}>我已核对最新资料，确认保存当前表单</Checkbox>
        </>}
      </Space>}
      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 16 }}>
        <Button disabled={busy} onClick={onClose}>取消</Button>
        <Button aria-label="保存" type="primary" htmlType="submit" loading={mutation.pending} disabled={recovery.pending || recoveryRequired}>保存</Button>
      </div>
    </Form>
  </Modal>;
}


// 每次打开确认框建立独立状态，取消后不会带入上次失败的提示。
function DeleteLocationDialog({ row, blocked, onClose, onSaved, onDenied }: {
  row: Location; blocked: boolean; onClose: () => void;
  onSaved: () => void; onDenied: (error: Error) => void;
}) {
  const deletion = useMutation(onDenied);
  return <Modal open title="删除工作地点" okText="确认删除" cancelText="取消"
    confirmLoading={deletion.pending} okButtonProps={{ danger: true, disabled: blocked || !!deletion.error }}
    onCancel={() => { if (!deletion.pending) onClose(); }}
    onOk={() => {
      if (blocked || deletion.pending || deletion.error) return;
      // 携带用户实际看到的版本，不能自动删除其他人刚修改的记录。
      void deletion.run(() => result(erpApi.DELETE('/api/v1/organization/work-locations/{location_id}', {
        params: { path: { location_id: row.id } }, body: { expected_version: row.version },
      })), onSaved);
    }}>
    <p>即将删除工作地点“{row.name}”。</p>
    {/* 删除是软删除且没有恢复入口，确认前必须讲清后果。 */}
    <p>删除后将从工作地点列表中移除，且不能恢复。已被引用的地点不能删除，可改为弃用或永久停用。</p>
    {deletion.error && <Alert type="error" title={deletion.error.message} description="请取消并刷新列表，核对最新资料后再操作。" />}
  </Modal>;
}
