import { useCallback, useState } from 'react';
import { Alert, Button, Form, Input, Modal, Space, Table } from 'antd';
import { api, type Schema } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { CodeValue } from '../../shared/presentation/DataValue';

type Company = Schema['CompanyOut'];
type Dialog = { kind: 'create' } | { kind: 'edit'; row: Company } | { kind: 'status'; row: Company };

// 系统只允许一家公司；每个动作由后端按各自权限再校验一次。
export function CompanyPanel({ canCreate, canEdit, canSetStatus, onChanged }: { canCreate: boolean; canEdit: boolean; canSetStatus: boolean; onChanged: () => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => api.companies(signal), []), { refreshOnPermissionsChanged: true });
  const [dialog, setDialog] = useState<Dialog>();
  if (dialog && !(dialog.kind === 'create' ? canCreate : dialog.kind === 'edit' ? canEdit : canSetStatus)) setDialog(undefined);
  const close = () => setDialog(undefined);
  const saved = () => { setDialog(undefined); state.reload(); onChanged(); };
  const denied = (error: Error) => { setDialog(undefined); state.deny(error); };
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const actions = (_: unknown, row: Company) => <Space size={4} wrap>
    {canEdit && <Button size="small" type="link" onClick={() => setDialog({ kind: 'edit', row })}>编辑公司资料</Button>}
    {canSetStatus && <Button size="small" type="link" danger={row.status === 'ACTIVE'} onClick={() => setDialog({ kind: 'status', row })}>{row.status === 'ACTIVE' ? '停用公司' : '启用公司'}</Button>}
  </Space>;
  return <>
    {state.data.length === 0
      ? <Alert type="info" title="尚未初始化公司"
        action={canCreate ? <Button type="primary" onClick={() => setDialog({ kind: 'create' })}>初始化公司</Button> : undefined} />
      : <Table rowKey="id" dataSource={state.data} pagination={false} columns={[
        { title: '公司编码', dataIndex: 'code', render: (value: string) => <CodeValue value={value} /> },
        { title: '公司名称', dataIndex: 'name' },
        { title: '状态', dataIndex: 'status', render: (value: string) => <EnumTag domain="organization" value={value} /> },
        ...(canEdit || canSetStatus ? [{ title: '操作', render: actions }] : []),
      ]} />}
    {dialog && dialog.kind !== 'status' && <CompanyEditor key={dialog.kind === 'edit' ? `edit-${dialog.row.id}` : 'create'} row={dialog.kind === 'edit' ? dialog.row : undefined} onClose={close} onSaved={saved} onDenied={denied} />}
    {dialog && dialog.kind === 'status' && <CompanyStatusDialog key={`status-${dialog.row.id}`} row={dialog.row} onClose={close} onSaved={saved} onDenied={denied} />}
  </>;
}

function CompanyEditor({ row, onClose, onSaved, onDenied }: { row?: Company; onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void }) {
  const mutation = useMutation(onDenied);
  return <Modal open title={row ? '编辑公司资料' : '初始化公司'} footer={null} destroyOnHidden onCancel={() => { if (!mutation.pending) onClose(); }}>
    <Form layout="vertical" initialValues={{ name: row?.name }} onFinish={(values: { name: string }) => void mutation.run(
      () => row
        ? api.updateCompany(row.id, { name: values.name.trim(), expected_version: row.version })
        : api.createCompany({ name: values.name.trim(), status: 'ACTIVE' }),
      onSaved,
    )}>
      <Form.Item name="name" label="公司名称" rules={[{ required: true, whitespace: true, message: '请输入公司名称' }]}><Input maxLength={128} placeholder="请输入公司全称" disabled={mutation.pending} /></Form.Item>
      {mutation.error && <Alert type="error" style={{ marginBottom: 16 }} title={mutation.error.message} description="输入已保留；若资料已变化，请取消并刷新后再操作。" />}
      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 16 }}>
        <Button disabled={mutation.pending} onClick={onClose}>取消</Button>
        <Button type="primary" htmlType="submit" loading={mutation.pending}>保存</Button>
      </div>
    </Form>
  </Modal>;
}

function CompanyStatusDialog({ row, onClose, onSaved, onDenied }: { row: Company; onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void }) {
  const mutation = useMutation(onDenied);
  const stopping = row.status === 'ACTIVE';
  return <Modal open title={stopping ? '停用公司' : '启用公司'} okText={stopping ? '确认停用' : '确认启用'} cancelText="取消"
    confirmLoading={mutation.pending} okButtonProps={{ danger: stopping, disabled: !!mutation.error }}
    onCancel={() => { if (!mutation.pending) onClose(); }}
    onOk={() => {
      if (mutation.pending || mutation.error) return;
      // 携带用户看到的版本，避免覆盖他人刚做的修改。
      void mutation.run(() => api.updateCompany(row.id, { status: stopping ? 'INACTIVE' : 'ACTIVE', expected_version: row.version }), onSaved);
    }}>
    <p>即将{stopping ? '停用' : '启用'}公司“{row.name}”。</p>
    {stopping && <p>停用前需要先停用公司下的全部部门和职位，结束有效人员和任职，并移除相关授权；不满足时系统会拒绝停用。</p>}
    {mutation.error && <Alert type="error" title={mutation.error.message} description="请取消并核对后再操作；资料已变化时先刷新。" />}
  </Modal>;
}
