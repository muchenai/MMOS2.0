import { useCallback } from 'react';
import { Alert, Modal, Table } from 'antd';
import { erpApi } from '../../shared/api/client';
import { api, ApiError, result } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';

// 预览不会写数据。只有明确确认且预览版本未变化时，才调用建立操作。
export function InitialDepartmentsDialog({ onClose, onSaved, onDenied }: {
  onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void;
}) {
  const preview = useResource(useCallback(async (signal: AbortSignal) => {
    const options = await api.departmentOptions(signal, { operation: 'create_department' });
    const root = options.find(item => item.kind === 'COMPANY');
    if (!root) throw new Error('初始化需要全公司部门查看、新增权限和有效公司配置。');
    const plan = await result(erpApi.POST('/api/v1/organization/structure/department-initialization', { body: { company_id: root.company_id, apply: false }, signal }));
    return { companyId: root.company_id, plan };
  }, []));
  const mutation = useMutation(onDenied);
  const blocked = !preview.data || preview.loading || !!preview.error || !!mutation.error || preview.data.plan.items.some(item => item.action === 'REVIEW_REQUIRED');
  return <Modal open width={720} title="预览初始部门方案" okText="确认建立" cancelText="暂不建立" confirmLoading={mutation.pending} okButtonProps={{ disabled: blocked }}
    cancelButtonProps={{ disabled: mutation.pending }}
    onCancel={() => { if (!mutation.pending) onClose(); }} onOk={() => {
      if (blocked || !preview.data || mutation.pending) return;
      void mutation.run(() => result(erpApi.POST('/api/v1/organization/structure/department-initialization', {
        body: { company_id: preview.data!.companyId, apply: true, fingerprint: preview.data!.plan.fingerprint },
      })), onSaved);
    }}>
    <Alert type="info" title="同名部门需核对；已有资料不覆盖。" />
    {preview.error instanceof ApiError && preview.error.status === 409 && preview.error.message.includes("公司归属")
      ? <Alert type="warning" title="公司归属尚未确认" description="请先核对公司配置，再预览初始部门方案。" />
      : !preview.data ? <ResourceState error={preview.error} reload={preview.reload} /> : <Table rowKey={row => `${row.parent_name ?? ''}/${row.name}`} pagination={false} size="small" dataSource={preview.data.plan.items} columns={[
      { title: '部门', dataIndex: 'name' }, { title: '上级', dataIndex: 'parent_name', render: value => value ?? '一级部门' },
      { title: '处理', dataIndex: 'action', render: (value: string) => ({ CREATE: '新建', KEEP: '保留已有初始化记录', REVIEW_REQUIRED: '存在冲突，需核对' }[value]) },
    ]} />}
    {mutation.error && <Alert type="error" title={mutation.error.message} description="请关闭并重新预览，核对变化后再执行。" />}
  </Modal>;
}
