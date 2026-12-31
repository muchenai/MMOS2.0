import { useCallback, useMemo, useState } from 'react';
import { ClampedCellText, ScrollableListPage } from '@mmos/ui';
import { Alert, Button, Drawer, Form, Input, Modal, Space, Table, Tag, Typography, message } from 'antd';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { payrollApi, type PayrollEntityChangeRow, type PayrollEntityRow } from './api';
import { ENTITY_CHANGE_ACTION_LABELS } from './presentation';

type EntityTab = 'all' | 'enabled' | 'disabled';

export function PayrollEntitiesPage() {
  const [tab, setTab] = useState<EntityTab>('all');
  const [searchInput, setSearchInput] = useState('');
  const [appliedSearch, setAppliedSearch] = useState('');

  const [editModalOpen, setEditModalOpen] = useState(false);
  const [editingEntity, setEditingEntity] = useState<PayrollEntityRow | null>(null);
  const [form] = Form.useForm();
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const [statusTarget, setStatusTarget] = useState<PayrollEntityRow | null>(null);
  const [statusReason, setStatusReason] = useState('');
  const [statusSubmitting, setStatusSubmitting] = useState(false);

  const [historyEntity, setHistoryEntity] = useState<PayrollEntityRow | null>(null);
  const [historyRows, setHistoryRows] = useState<PayrollEntityChangeRow[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);

  const state = useResource(
    useCallback((signal: AbortSignal) => payrollApi.entities({ search: appliedSearch }, signal), [appliedSearch]),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );

  const visibleItems = useMemo(() => {
    const items = state.data?.items ?? [];
    if (tab === 'enabled') return items.filter(item => item.is_enabled);
    if (tab === 'disabled') return items.filter(item => !item.is_enabled);
    return items;
  }, [state.data?.items, tab]);

  const canManage = Boolean(state.data?.can_manage);

  function openCreateModal() {
    setEditingEntity(null);
    setFormError(null);
    form.resetFields();
    setEditModalOpen(true);
  }

  function openEditModal(row: PayrollEntityRow) {
    setEditingEntity(row);
    setFormError(null);
    form.setFieldsValue({
      code: row.code,
      name: row.name,
      taxpayer_id: row.taxpayer_id,
      region_note: row.region_note,
      reason: '',
    });
    setEditModalOpen(true);
  }

  async function handleSaveEntity() {
    try {
      const values = await form.validateFields();
      setSubmitting(true);
      setFormError(null);
      if (editingEntity) {
        await payrollApi.updateEntity(editingEntity.id, {
          name: values.name.trim(),
          taxpayer_id: (values.taxpayer_id ?? '').trim(),
          region_note: (values.region_note ?? '').trim(),
          reason: (values.reason ?? '').trim(),
          expected_version: editingEntity.version,
        });
        message.success('公司发薪主体已更新并留存前后快照');
      } else {
        await payrollApi.createEntity({
          code: values.code.trim().toUpperCase(),
          name: values.name.trim(),
          taxpayer_id: (values.taxpayer_id ?? '').trim(),
          region_note: (values.region_note ?? '').trim(),
        });
        message.success('公司发薪主体已新增，下游页面已动态同步');
      }
      setEditModalOpen(false);
      state.reload();
    } catch (err) {
      if (err && typeof err === 'object' && 'errorFields' in err) return;
      setFormError(err instanceof Error ? err.message : '保存发薪主体失败');
    } finally {
      setSubmitting(false);
    }
  }

  async function handleConfirmStatus() {
    if (!statusTarget) return;
    setStatusSubmitting(true);
    try {
      await payrollApi.setEntityStatus(statusTarget.id, {
        is_enabled: !statusTarget.is_enabled,
        reason: statusReason.trim(),
        expected_version: statusTarget.version,
      });
      message.success(statusTarget.is_enabled ? '已停用该发薪主体（历史引用保持只读可查）' : '已重新启用该发薪主体');
      setStatusTarget(null);
      setStatusReason('');
      state.reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '更新主体状态失败');
    } finally {
      setStatusSubmitting(false);
    }
  }

  async function openHistory(row: PayrollEntityRow) {
    setHistoryEntity(row);
    setHistoryLoading(true);
    try {
      const res = await payrollApi.entityChanges(row.id);
      setHistoryRows(res.items);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '读取主体变更留痕失败');
      setHistoryRows([]);
    } finally {
      setHistoryLoading(false);
    }
  }

  return (
    <>
      <ScrollableListPage
        title="公司发薪主体配置"
        activeKey={tab}
        onTabChange={key => setTab(key as EntityTab)}
        tabs={[
          { key: 'all', label: `全部主体（${state.data?.items.length ?? 0}）` },
          { key: 'enabled', label: `启用中（${(state.data?.items ?? []).filter(i => i.is_enabled).length}）` },
          { key: 'disabled', label: `已停用（${(state.data?.items ?? []).filter(i => !i.is_enabled).length}）` },
        ]}
        actions={
          <Space>
            <Button onClick={() => state.reload()}>刷新</Button>
            {canManage && (
              <Button type="primary" onClick={openCreateModal}>
                新增发薪主体
              </Button>
            )}
          </Space>
        }
        filters={
          <Space wrap>
            <Input.Search
              allowClear
              style={{ width: 280 }}
              placeholder="搜索主体名称、编码、税号或地区说明"
              value={searchInput}
              onChange={event => setSearchInput(event.target.value)}
              onSearch={value => setAppliedSearch(value.trim())}
            />
            <Typography.Text type="secondary">
              独立发薪主体将同步至个人薪资档案及月度算薪核算，不影响公司组织架构。
            </Typography.Text>
          </Space>
        }
      >
        {!state.data ? (
          <ResourceState error={state.error} reload={state.reload} />
        ) : (
          <Table<PayrollEntityRow>
            rowKey="id"
            bordered
            loading={state.loading}
            dataSource={visibleItems}
            pagination={false}
            scroll={{ x: 1386 }}
            locale={{ emptyText: '暂无公司发薪主体' }}
            columns={[
              { title: '主体编码', dataIndex: 'code', width: 130 },
              {
                title: '公司名称',
                dataIndex: 'name',
                width: 240,
                render: (value: string, row) => (
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 600 }}>
                    <ClampedCellText text={value} lines={1} />
                    {!row.is_enabled && <Tag>已停用</Tag>}
                  </div>
                ),
              },
              {
                title: '纳税人识别号',
                dataIndex: 'taxpayer_id',
                width: 200,
                render: (value: string) => value || <Typography.Text type="secondary">未填写</Typography.Text>,
              },
              {
                title: '参保/发薪地区说明',
                dataIndex: 'region_note',
                width: 240,
                render: (value: string) => <ClampedCellText text={value} emptyText="—" />,
              },
              {
                title: '状态',
                dataIndex: 'is_enabled',
                width: 96,
                render: (enabled: boolean) => <Tag color={enabled ? 'green' : 'default'}>{enabled ? '启用' : '停用'}</Tag>,
              },
              { title: '关联档案数', dataIndex: 'profile_count', width: 110, align: 'right' },
              {
                title: '最近更新',
                dataIndex: 'updated_at',
                width: 170,
                render: (value: string, row) => (
                  <>
                    <span style={{ whiteSpace: 'nowrap' }}>{formatDateTime(value)}</span>
                    {row.updated_by_name && <ClampedCellText text={row.updated_by_name} lines={1} secondary />}
                  </>
                ),
              },
              {
                title: '操作',
                key: 'actions',
                width: 200,
                fixed: 'right',
                render: (_, row) => (
                  <Space size={4}>
                    <Button type="link" size="small" onClick={() => openHistory(row)}>
                      变更留痕
                    </Button>
                    {canManage && (
                      <>
                        <Button type="link" size="small" onClick={() => openEditModal(row)}>
                          编辑
                        </Button>
                        <Button
                          type="link"
                          size="small"
                          danger={row.is_enabled}
                          onClick={() => {
                            setStatusTarget(row);
                            setStatusReason('');
                          }}
                        >
                          {row.is_enabled ? '停用' : '启用'}
                        </Button>
                      </>
                    )}
                  </Space>
                ),
              },
            ]}
          />
        )}
      </ScrollableListPage>

      <Modal
        open={editModalOpen}
        title={editingEntity ? `编辑发薪主体 · ${editingEntity.name}` : '新增公司发薪主体'}
        okText="保存"
        cancelText="取消"
        confirmLoading={submitting}
        onOk={handleSaveEntity}
        onCancel={() => setEditModalOpen(false)}
        destroyOnHidden
      >
        {formError && <Alert type="error" showIcon style={{ marginBottom: 16 }} title={formError} />}
        <Form form={form} layout="vertical">
          <Form.Item
            name="code"
            label="唯一编码"
            rules={[{ required: true, message: '请输入唯一编码（如 MUCHEN / CHENGCHEN）' }]}
          >
            <Input disabled={Boolean(editingEntity)} placeholder="2-32位大写字母/数字/下划线" maxLength={32} />
          </Form.Item>
          <Form.Item
            name="name"
            label="公司名称"
            rules={[{ required: true, message: '请输入公司发薪主体名称' }]}
          >
            <Input placeholder="例如：沐晨" maxLength={128} />
          </Form.Item>
          <Form.Item
            name="taxpayer_id"
            label="纳税人识别号"
            rules={[{ required: true, whitespace: true, message: '请输入纳税人识别号（统一社会信用代码）' }]}
          >
            <Input placeholder="请输入统一社会信用代码/税号" maxLength={64} />
          </Form.Item>
          <Form.Item name="region_note" label="参保/发薪地区说明（选填）">
            <Input placeholder="例如：成都地区归属沐晨发放" maxLength={255} />
          </Form.Item>
          {editingEntity && (
            <Form.Item name="reason" label="变更说明">
              <Input placeholder="记录名称或税号修改原因，系统自动保留前后快照" maxLength={500} />
            </Form.Item>
          )}
        </Form>
      </Modal>

      <Modal
        open={Boolean(statusTarget)}
        title={statusTarget?.is_enabled ? `确认停用「${statusTarget.name}」` : `确认启用「${statusTarget?.name ?? ''}」`}
        okText={statusTarget?.is_enabled ? '确认停用' : '确认启用'}
        okButtonProps={{ danger: Boolean(statusTarget?.is_enabled) }}
        cancelText="取消"
        confirmLoading={statusSubmitting}
        onOk={handleConfirmStatus}
        onCancel={() => setStatusTarget(null)}
        destroyOnHidden
      >
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          title={
            statusTarget?.is_enabled
              ? '停用前将校验不存在同日冲突待核任务；停用后新业务不可选择该主体，历史薪资档案仍保持只读可查。'
              : '重新启用后，该主体将再次出现在新建薪资档案与下游可选清单中。'
          }
        />
        <Input.TextArea
          rows={2}
          placeholder="请输入启停说明（选填）"
          value={statusReason}
          onChange={event => setStatusReason(event.target.value)}
          maxLength={500}
        />
      </Modal>

      <Drawer
        open={Boolean(historyEntity)}
        title={`发薪主体变更快照 · ${historyEntity?.name ?? ''}`}
        size="min(100vw, 1024px)"
        onClose={() => setHistoryEntity(null)}
      >
        <Table<PayrollEntityChangeRow>
          rowKey="id"
          bordered
          size="small"
          loading={historyLoading}
          dataSource={historyRows}
          pagination={false}
          scroll={{ x: 950 }}
          columns={[
            {
              title: '动作',
              dataIndex: 'action',
              width: 100,
              render: (value: string) => <Tag>{ENTITY_CHANGE_ACTION_LABELS[value] ?? value}</Tag>,
            },
            {
              title: '变更前名称/税号',
              key: 'before',
              width: 210,
              render: (_, row) => {
                const name = String(row.before_snapshot?.name ?? '');
                const tax = String(row.before_snapshot?.taxpayer_id ?? '');
                return name ? `${name}${tax ? ` (${tax})` : ''}` : '—';
              },
            },
            {
              title: '变更后名称/税号',
              key: 'after',
              width: 210,
              render: (_, row) => {
                const name = String(row.after_snapshot?.name ?? '');
                const tax = String(row.after_snapshot?.taxpayer_id ?? '');
                return name ? `${name}${tax ? ` (${tax})` : ''}` : '—';
              },
            },
            { title: '变更说明', dataIndex: 'reason', width: 180, render: (v: string) => <ClampedCellText text={v} emptyText="—" /> },
            { title: '操作人', dataIndex: 'actor_name', width: 100, render: (v: string | null) => v || '系统' },
            { title: '时间', dataIndex: 'created_at', width: 150, render: formatDateTime },
          ]}
        />
      </Drawer>
    </>
  );
}

export default PayrollEntitiesPage;
