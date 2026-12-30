import { useCallback, useState } from 'react';
import {
  Alert,
  Button,
  Empty,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import {
  contractTemplatesApi,
  type ContractSigningEntityItem,
} from './contractTemplatesApi';

export function ContractSigningEntitiesTab({ canManage }: { canManage: boolean }) {
  const load = useCallback(
    (signal: AbortSignal) => contractTemplatesApi.listSigningEntities(signal),
    [],
  );
  const state = useResource(load, {
    preserveDataOnReload: true,
    refreshOnPermissionsChanged: true,
  });

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ContractSigningEntityItem | null>(null);
  const [form] = Form.useForm();
  const saveMut = useMutation();
  const verifyMut = useMutation();
  const [verifyingId, setVerifyingId] = useState<number | null>(null);

  const data = state.data;

  function openCreate() {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({ silent_sign_enabled: false, is_enabled: false });
    saveMut.reset();
    setModalOpen(true);
  }

  function openEdit(row: ContractSigningEntityItem) {
    setEditing(row);
    form.setFieldsValue({
      company_id: row.company_id,
      fadada_corp_open_id: row.fadada_corp_open_id,
      default_seal_id: row.default_seal_id,
      cross_page_seal_id: row.cross_page_seal_id,
      silent_sign_enabled: row.silent_sign_enabled,
      legal_representative: row.legal_representative,
      registered_address: row.registered_address,
      contact_phone: row.contact_phone,
      is_enabled: row.is_enabled,
    });
    saveMut.reset();
    setModalOpen(true);
  }

  async function handleSave() {
    const values = await form.validateFields();
    if (editing) {
      await saveMut.run(
        () =>
          contractTemplatesApi.updateSigningEntity(editing.id, {
            fadada_corp_open_id: values.fadada_corp_open_id.trim(),
            default_seal_id: values.default_seal_id.trim(),
            cross_page_seal_id: (values.cross_page_seal_id || '').trim(),
            silent_sign_enabled: Boolean(values.silent_sign_enabled),
            legal_representative: (values.legal_representative || '').trim(),
            registered_address: (values.registered_address || '').trim(),
            contact_phone: (values.contact_phone || '').trim(),
            is_enabled: Boolean(values.is_enabled),
          }),
        () => {
          message.success('签约主体配置已更新');
          setModalOpen(false);
          state.reload();
        },
      );
    } else {
      await saveMut.run(
        () =>
          contractTemplatesApi.createSigningEntity({
            company_id: Number(values.company_id),
            fadada_corp_open_id: values.fadada_corp_open_id.trim(),
            default_seal_id: values.default_seal_id.trim(),
            cross_page_seal_id: (values.cross_page_seal_id || '').trim(),
            silent_sign_enabled: Boolean(values.silent_sign_enabled),
            legal_representative: (values.legal_representative || '').trim(),
            registered_address: (values.registered_address || '').trim(),
            contact_phone: (values.contact_phone || '').trim(),
            is_enabled: Boolean(values.is_enabled),
          }),
        () => {
          message.success('签约主体配置已新增');
          setModalOpen(false);
          state.reload();
        },
      );
    }
  }

  async function handleVerify(row: ContractSigningEntityItem) {
    setVerifyingId(row.id);
    try {
      await verifyMut.run(
        () => contractTemplatesApi.verifySigningEntity(row.id),
        res => {
          if (res.ok) {
            message.success(`「${row.company_name}」连通性校验通过`);
          } else {
            message.warning(`「${row.company_name}」连通性校验未通过：${res.message}`);
          }
          state.reload();
        },
      );
    } finally {
      setVerifyingId(null);
    }
  }

  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: 'minmax(0, 1fr)',
        gap: 12,
        width: '100%',
        maxWidth: '100%',
        minWidth: 0,
      }}
    >
      <Alert
        type="info"
        showIcon
        title="签约主体与自动盖章说明"
        description="按签约公司独立配置法大大企业 ID、电子公章与自动盖章授权；未启用或未开通自动盖章的公司将被拦截发送，避免误盖其他公司公章。"
      />

      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: 8,
          alignItems: 'center',
          justifyContent: 'space-between',
          width: '100%',
          maxWidth: '100%',
          minWidth: 0,
        }}
      >
        <Button onClick={state.reload}>刷新</Button>
        {canManage && (
          <Button type="primary" onClick={openCreate}>
            新增签约主体
          </Button>
        )}
      </div>

      {verifyMut.error && (
        <Alert type="error" showIcon title={verifyMut.error.message} closable onClose={verifyMut.reset} />
      )}

      {state.error ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table<ContractSigningEntityItem>
          rowKey="id"
          className="signing-entities-table"
          rowClassName={row => (row.is_enabled ? 'signing-entity-row--enabled' : 'signing-entity-row--disabled')}
          loading={state.loading}
          dataSource={data?.items ?? []}
          scroll={{ x: canManage ? 1690 : 1480 }}
          pagination={false}
          locale={{
            emptyText: (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂未配置签约主体电子签信息" />
            ),
          }}
          columns={[
            {
              title: '签约公司',
              dataIndex: 'company_name',
              width: 210,
              fixed: 'left',
              render: (name: string, row) => (
                <Typography.Text strong={row.is_enabled} type={row.is_enabled ? undefined : 'secondary'}>
                  {name}
                </Typography.Text>
              ),
            },
            {
              title: '启用状态',
              width: 145,
              render: (_, row) => (
                <div style={{ display: 'inline-flex', gap: 4, whiteSpace: 'nowrap' }}>
                  <Tag color={row.is_enabled ? 'green' : 'default'}>
                    {row.is_enabled ? '已启用' : '未启用'}
                  </Tag>
                  {row.dispatch_ready && <Tag color="blue">可发单</Tag>}
                </div>
              ),
            },
            {
              title: '自动盖章授权',
              width: 115,
              render: (_, row) =>
                row.silent_sign_enabled ? (
                  <Tag color="success">已开通</Tag>
                ) : (
                  <Tag color="warning">未开通</Tag>
                ),
            },
            {
              title: '接口测试状态',
              width: 210,
              render: (_, row) => {
                if (!row.last_verified_at) return '尚未校验';
                const ok = Boolean(row.last_verify_result?.ok);
                const msg = String(row.last_verify_result?.message || '');
                return (
                  <Space size={4} wrap>
                    <Tag color={ok ? 'success' : 'error'}>{ok ? '通过' : '失败'}</Tag>
                    <span>{formatDateTime(row.last_verified_at)}</span>
                    {msg && <span style={{ color: '#6b7280', fontSize: 12 }}>{msg}</span>}
                  </Space>
                );
              },
            },
            {
              title: '法大大企业实名认证编号',
              dataIndex: 'fadada_corp_open_id',
              width: 220,
              render: (val: string) =>
                val ? (
                  <Typography.Text
                    copyable={{ text: val, tooltips: ['复制编号', '已复制'] }}
                    ellipsis={{ tooltip: val }}
                    style={{ maxWidth: 192 }}
                  >
                    {val}
                  </Typography.Text>
                ) : (
                  '—'
                ),
            },
            { title: '默认公章 ID', dataIndex: 'default_seal_id', width: 150 },
            {
              title: '骑缝章 ID',
              width: 150,
              render: (_, row) => row.cross_page_seal_id || '复用默认公章',
            },
            { title: '法定代表人', dataIndex: 'legal_representative', width: 110, render: v => v || '—' },
            {
              title: '注册地址',
              dataIndex: 'registered_address',
              width: 170,
              ellipsis: true,
              render: v => v || '—',
            },
            ...(canManage
              ? [
                  {
                    title: '操作',
                    key: 'actions',
                    fixed: 'right' as const,
                    width: 210,
                    render: (_: unknown, row: ContractSigningEntityItem) => (
                      <div style={{ display: 'inline-flex', gap: 4, whiteSpace: 'nowrap' }}>
                        <Button type="link" size="small" onClick={() => openEdit(row)}>
                          编辑
                        </Button>
                        <Button
                          type="link"
                          size="small"
                          loading={verifyingId === row.id}
                          onClick={() => void handleVerify(row)}
                        >
                          测试连接
                        </Button>
                      </div>
                    ),
                  },
                ]
              : []),
          ]}
        />
      )}

      <Modal
        open={modalOpen}
        title={editing ? `编辑签约主体：${editing.company_name}` : '新增签约主体'}
        width={620}
        onCancel={() => setModalOpen(false)}
        footer={
          <Space>
            <Button onClick={() => setModalOpen(false)}>取消</Button>
            <Button type="primary" loading={saveMut.pending} onClick={() => void handleSave()}>
              保存配置
            </Button>
          </Space>
        }
      >
        <Form form={form} layout="vertical">
          <Form.Item
            label="签约公司主体"
            name="company_id"
            rules={[{ required: true, message: '请选择签约公司主体' }]}
          >
            <Select
              disabled={Boolean(editing)}
              placeholder="请选择签约公司"
              options={(data?.company_options ?? []).map(c => ({
                value: c.id,
                label: c.extra === 'configured' && !editing ? `${c.name}（已配置）` : c.name,
                disabled: c.extra === 'configured' && !editing,
              }))}
            />
          </Form.Item>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
            <Form.Item
              label="法大大企业实名认证编号"
              name="fadada_corp_open_id"
              rules={[{ required: true, whitespace: true, message: '请填写法大大企业实名认证编号' }]}
            >
              <Input placeholder="请从法大大后台复制企业实名认证编号" />
            </Form.Item>
            <Form.Item
              label="默认企业公章 ID"
              name="default_seal_id"
              rules={[{ required: true, whitespace: true, message: '请填写默认公章 ID' }]}
            >
              <Input placeholder="用于落款自动盖章" />
            </Form.Item>
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
            <Form.Item label="骑缝章 ID（留空复用默认公章）" name="cross_page_seal_id">
              <Input placeholder="可选" />
            </Form.Item>
            <Form.Item label="法定代表人" name="legal_representative">
              <Input placeholder="例如 张明" />
            </Form.Item>
          </div>
          <Form.Item label="公司注册地址" name="registered_address">
            <Input placeholder="公司营业执照注册地址" />
          </Form.Item>
          <Form.Item label="企业联系电话" name="contact_phone">
            <Input placeholder="可选" />
          </Form.Item>
          <div style={{ display: 'flex', gap: 24 }}>
            <Form.Item label="已开通自动盖章授权" name="silent_sign_enabled" valuePropName="checked">
              <Switch />
            </Form.Item>
            <Form.Item label="启用该签约主体配置" name="is_enabled" valuePropName="checked">
              <Switch />
            </Form.Item>
          </div>
        </Form>
        {saveMut.error && <Alert type="error" showIcon title={saveMut.error.message} />}
      </Modal>
    </div>
  );
}
