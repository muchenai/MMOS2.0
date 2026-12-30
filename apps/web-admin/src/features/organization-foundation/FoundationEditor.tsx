import { useCallback, useEffect, useState } from 'react';
import { Alert, Button, DatePicker, Form, Input, InputNumber, Modal, Select } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { erpApi } from '../../shared/api/client';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { api, ApiError, result, type Schema } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';

type Department = Schema['OrganizationOut'];
type Position = Schema['PositionOut'];
type Values = {
  name: string; parent_id: number; department_id: number; status: 'ACTIVE' | 'INACTIVE';
  sort_order: number; remarks: string; manager_user_id?: number; default_manager_id?: number;
  key_position_type?: string; bonus_level?: string;
  validity_mode: 'DATE_RANGE' | 'ALWAYS_ENABLED' | 'ALWAYS_DISABLED'; valid_from?: Dayjs; valid_until?: Dayjs;
};

// 部门、岗位使用相同的保存体验，字段仍分别校验，不把岗位配置当成人员调动。
export function FoundationEditor({ kind, department, position, selectedDepartment, canSetStatus, onClose, onSaved, onDenied }: {
  kind: 'department' | 'position'; department?: Department; position?: Position;
  selectedDepartment?: number; canSetStatus: boolean;
  onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void;
}) {
  const [form] = Form.useForm<Values>();
  const mode = Form.useWatch('validity_mode', form);
  // 一次打开表单只生成一个请求编号，网络重试沿用它。
  const [requestKey] = useState(createIdempotencyKey);
  const mutation = useMutation(onDenied);
  const row = department ?? position;
  const options = useResource(useCallback((signal: AbortSignal) => {
    if (kind === 'department' && department) return Promise.resolve([]);
    return api.departmentOptions(signal, kind === 'department' ? { operation: 'create_department' } : undefined);
  }, [kind, department]));
  const root = options.data?.find(item => item.kind === 'COMPANY');
  const companyId = row?.company_id ?? root?.company_id ?? options.data?.[0]?.company_id;
  const departmentOptions = (options.data ?? []).filter(item => item.kind === 'DEPARTMENT');
  const [managerSearchInput, setManagerSearchInput] = useState('');
  const [managerSearch, setManagerSearch] = useState('');
  useEffect(() => {
    const timer = window.setTimeout(() => setManagerSearch(managerSearchInput), 300);
    return () => window.clearTimeout(timer);
  }, [managerSearchInput]);
  const configuration = useResource(useCallback((signal: AbortSignal) => {
    if (kind !== 'position' || !companyId) return Promise.resolve({ key_position_type: [], bonus_level: [] });
    return result(erpApi.GET('/api/v1/organization/structure/position-configuration-options', { params: { query: { company_id: companyId } }, signal }));
  }, [companyId, kind]));
  const selectedPersonId = position?.default_manager_id;
  const managers = useResource(useCallback((signal: AbortSignal) => {
    // 新部门可先建立，再配置账号；不额外打开员工全量查询入口。
    if (!companyId || kind === 'department' && !department) return Promise.resolve([]);
    return result(erpApi.GET('/api/v1/organization/structure/manager-options', {
      params: {
        query: {
          company_id: companyId,
          search: managerSearch,
          ...(department ? { department_id: department.organization_id } : {}),
          ...(department?.manager_user_id != null ? { selected_user_id: department.manager_user_id } : {}),
          ...(selectedPersonId != null ? { selected_person_id: selectedPersonId } : {}),
        },
      },
      signal,
    }));
  }, [companyId, department, selectedPersonId, kind, managerSearch]));
  const initial: Partial<Values> = {
    name: department?.organization_name ?? position?.position_name,
    parent_id: department?.parent_id ?? selectedDepartment ?? root?.id ?? options.data?.[0]?.id,
    // 编辑已有岗位时只沿用岗位自身归属；页面选中的部门仅用于新建岗位。
    department_id: position ? position.department_id ?? undefined : selectedDepartment,
    status: row?.status ?? 'ACTIVE', sort_order: department?.sort_order ?? 0, remarks: department?.remarks ?? '',
    manager_user_id: department?.manager_user_id ?? undefined, default_manager_id: position?.default_manager_id ?? undefined,
    validity_mode: position?.validity_mode as Values['validity_mode'] || undefined,
    key_position_type: position?.key_position_type || undefined, bonus_level: position?.bonus_level || undefined,
    valid_from: position?.valid_from ? dayjs(position.valid_from) : undefined,
    valid_until: position?.valid_until ? dayjs(position.valid_until) : undefined,
  };
  const title = `${row ? '编辑' : '新建'}${kind === 'department' ? '部门' : '职位'}`;
  return <Modal open title={title} footer={null} onCancel={() => { if (!mutation.pending) onClose(); }}>
    {options.error instanceof ApiError && options.error.status === 409 && options.error.message.includes("公司归属")
      ? <Alert type="warning" title="公司归属尚未确认" description="请先核对公司配置，确认后再新建部门。" />
      : options.loading || options.error ? <ResourceState error={options.error} reload={options.reload} /> : !companyId ? <Alert type="warning" title="公司归属尚未确认，请先完成公司配置。" /> : <Form form={form} layout="vertical" initialValues={initial} onFinish={(values: Values) => {
      if (managers.error) return;
      void mutation.run(async () => {
        const common = { name: values.name, company_id: companyId, status: row?.status ?? (canSetStatus ? values.status : 'ACTIVE'), expected_version: row?.version ?? null, idempotency_key: row ? null : requestKey };
        if (kind === 'department') {
          // 编辑资料不偷偷移动部门，移动仍走原来单独的层级操作。
          const body: Schema['DepartmentProfileInput'] = { ...common, parent_id: department?.parent_id ?? values.parent_id,
            sort_order: values.sort_order ?? 0, remarks: values.remarks ?? '', manager_user_id: values.manager_user_id ?? null };
          if (department) return result(erpApi.PUT('/api/v1/organization/structure/departments/{object_id}', { params: { path: { object_id: department.organization_id } }, body }));
          return result(erpApi.POST('/api/v1/organization/structure/departments', { body }));
        }
        const body: Schema['PositionProfileInput'] = { ...common, department_id: values.department_id, default_manager_id: values.default_manager_id ?? null,
          key_position_type: values.key_position_type ?? '', bonus_level: values.bonus_level ?? '',
          validity_mode: values.validity_mode,
          // 永久模式下隐藏的旧日期不发送给服务器。
          valid_from: values.validity_mode === 'DATE_RANGE' ? values.valid_from?.format('YYYY-MM-DD') ?? null : null,
          valid_until: values.validity_mode === 'DATE_RANGE' ? values.valid_until?.format('YYYY-MM-DD') ?? null : null };
        if (position) return result(erpApi.PUT('/api/v1/organization/structure/positions/{object_id}', { params: { path: { object_id: position.position_id } }, body }));
        return result(erpApi.POST('/api/v1/organization/structure/positions', { body }));
      }, onSaved);
    }}>
      <Form.Item label="所属公司"><span>{row?.company_name ?? root?.name ?? '本公司'}</span></Form.Item>
      <Form.Item label={kind === 'department' ? '部门名称' : '职位名称'} name="name" rules={[{ required: true, whitespace: true, message: kind === 'department' ? '请输入部门名称' : '请输入职位名称' }]}><Input maxLength={128} placeholder={kind === 'department' ? '请输入部门名称' : '请输入职位名称'} disabled={mutation.pending} /></Form.Item>
      {kind === 'department' ? <>
        {!department && <Form.Item label="上级部门" name="parent_id" rules={[{ required: true, message: '请选择上级部门' }]}><Select showSearch optionFilterProp="label" placeholder="请选择上级部门" options={(options.data ?? []).map(item => ({ value: item.id, label: item.name }))} disabled={mutation.pending} /></Form.Item>}
        <Form.Item label="显示排序" name="sort_order"><InputNumber min={0} max={1000000} precision={0} style={{ width: '100%' }} placeholder="请输入显示排序（默认 0）" disabled={mutation.pending} /></Form.Item>
        <Form.Item label="备注" name="remarks"><Input.TextArea maxLength={1000} placeholder="选填，可填写部门职责或说明" disabled={mutation.pending} /></Form.Item>
        {department ? <Form.Item label="部门经理账号" name="manager_user_id"><Select allowClear showSearch filterOption={false} onSearch={setManagerSearchInput} loading={managers.loading} placeholder="选填，搜索并选择部门经理账号" disabled={mutation.pending} options={(managers.data ?? []).filter(item => item.user_id !== null).map(item => ({ value: item.user_id!, label: item.employee_no ? `${item.name}（${item.employee_no}）` : item.name }))} /></Form.Item> : <Alert type="info" style={{ marginBottom: 16 }} title="部门建立后，可在编辑中配置部门经理账号。" />}
      </> : <>
        <Form.Item label="所属部门" name="department_id" rules={[{ required: true, message: '请选择所属部门' }]}><Select aria-label="所属部门" showSearch optionFilterProp="label" placeholder="请选择所属部门" disabled={mutation.pending} options={departmentOptions.map(item => ({ value: item.id, label: item.name }))} /></Form.Item>
        {!position?.department_id && position && <Alert type="warning" style={{ marginBottom: 16 }} title="请核对职位部门与有效期；已被人员引用时不可改归属。" />}
        <Form.Item label="职位默认经理" name="default_manager_id"><Select allowClear showSearch filterOption={false} onSearch={setManagerSearchInput} loading={managers.loading} placeholder="选填，搜索并选择职位默认经理" disabled={mutation.pending} options={(managers.data ?? []).map(item => ({ value: item.person_id, label: item.employee_no ? `${item.name}（${item.employee_no}）` : item.name }))} /></Form.Item>
        <Form.Item label="有效性模式" name="validity_mode" rules={[{ required: true, message: '请选择有效性模式' }]}><Select aria-label="有效性模式" placeholder="请选择有效性模式" disabled={mutation.pending} options={[{ value: 'DATE_RANGE', label: '时间段' }, { value: 'ALWAYS_ENABLED', label: '永久启用' }, { value: 'ALWAYS_DISABLED', label: '永久停用' }]} /></Form.Item>
        {mode === 'DATE_RANGE' && <>
          <Form.Item label="启用时间" name="valid_from" rules={[{ required: true, message: '请选择启用时间' }]}><DatePicker style={{ width: '100%' }} placeholder="请选择启用时间" disabled={mutation.pending} /></Form.Item>
          <Form.Item label="截止日期" name="valid_until" dependencies={['valid_from']} rules={[{ required: true, message: '请选择截止日期' }, { validator: (_, value: Dayjs | undefined) => !value || !form.getFieldValue('valid_from') || !value.isBefore(form.getFieldValue('valid_from'), 'day') ? Promise.resolve() : Promise.reject(new Error('截止日期不能早于启用时间')) }]}><DatePicker style={{ width: '100%' }} placeholder="请选择截止日期" disabled={mutation.pending} /></Form.Item>
        </>}
        {(['key_position_type', 'bonus_level'] as const).map(field => <Form.Item key={field} label={field === 'key_position_type' ? '关键岗位类型' : '奖金级别'} name={field}>
          <Select allowClear showSearch optionFilterProp="label" loading={configuration.loading} disabled={mutation.pending || configuration.loading || !!configuration.error} options={(configuration.data?.[field] ?? []).map(value => ({ value, label: value }))} placeholder="选择已确认来源选项" />
        </Form.Item>)}
        {configuration.error && <Alert type="error" style={{ marginBottom: 16 }} title="职位选项读取失败" action={<Button onClick={configuration.reload}>重试</Button>} />}
      </>}
      {!row && canSetStatus && <Form.Item label="状态" name="status"><Select placeholder="请选择状态" options={[{ value: 'ACTIVE', label: '启用' }, { value: 'INACTIVE', label: '停用' }]} disabled={mutation.pending} /></Form.Item>}
      {managers.error && <Alert type="error" style={{ marginBottom: 16 }} title="经理选项读取失败，请重试后保存" action={<Button onClick={managers.reload}>重试</Button>} />}
      {mutation.error && <Alert type="error" style={{ marginBottom: 16 }} title={mutation.error.message} description="输入已保留；若资料已变化，请取消并刷新列表，核对后再操作。" />}
      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 16 }}>
        <Button disabled={mutation.pending} onClick={onClose}>取消</Button>
        <Button type="primary" htmlType="submit" loading={mutation.pending} disabled={Boolean(managers.error)}>保存</Button>
      </div>
    </Form>}
  </Modal>;
}

export function StructureDeleteDialog({ kind, id, name, version, canSetStatus, onClose, onSaved, onDenied }: {
  kind: 'department' | 'position'; id: number; name: string; version: number;
  canSetStatus?: boolean;
  onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void;
}) {
  const mutation = useMutation(onDenied);
  const label = kind === 'department' ? '部门' : '职位';
  return <Modal open title={`删除${label}`} okText="确认删除" cancelText="取消" confirmLoading={mutation.pending} okButtonProps={{ danger: true, disabled: !!mutation.error }}
    onCancel={() => { if (!mutation.pending) onClose(); }} onOk={() => {
      if (mutation.pending || mutation.error) return;
      const params = { params: { path: { object_id: id } }, body: { expected_version: version } };
      void mutation.run(() => kind === 'department' ? result(erpApi.DELETE('/api/v1/organization/structure/departments/{object_id}', params)) : result(erpApi.DELETE('/api/v1/organization/structure/positions/{object_id}', params)), onSaved);
    }}>
    <p>即将删除{label}“{name}”。</p>
    {/* 删除是软删除且没有恢复入口，确认前必须讲清后果。 */}
    <p>删除后将从组织列表中移除，且不能恢复。有下级、人员、任职、权限或来源引用时不能删除{canSetStatus ? `；只是暂停使用，请改用「启停${label}」` : ''}。</p>
    {mutation.error && <Alert type="error" title={mutation.error.message}
      description={canSetStatus && mutation.error.message.includes("请先处理引用")
        ? `如果只是停止使用，关闭弹窗后可从该行进入「启停${label}」。`
        : "请取消并核对引用；版本变化时先刷新列表。"} />}
  </Modal>;
}
