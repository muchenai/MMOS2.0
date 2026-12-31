import { Alert, Form, Input, Modal, Select, Switch, Typography } from 'antd';
import { ApiError, type Schema } from '../projects/api';
import { outputPersonTypeApi, type OutputPersonType } from './api';
import { useTypeMutation } from './useTypeMutation';

type Values = Pick<Schema['OutputPersonTypeCreateIn'], 'name' | 'aliases' | 'enabled' | 'notes'>;
function isVersionConflict(error: Error) {
  return error instanceof ApiError
    && error.status === 409
    && /(已变化|已变更|已更新|刷新)/.test(error.message);
}
export function OutputPersonTypeEditor({ row, registryVersion, onClose, onSaved, onDenied }: {
  row?: OutputPersonType; registryVersion: number; onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void;
}) {
  const [form] = Form.useForm<Values>();
  const [modal, context] = Modal.useModal();
  const mutation = useTypeMutation(onDenied);
  const cancel = () => {
    if (mutation.pending) return;
    if (!form.isFieldsTouched()) { onClose(); return; }
    modal.confirm({ title: '放弃未保存的修改？', okText: '放弃修改', cancelText: '继续编辑', onOk: onClose });
  };
  const save = () => void mutation.run(async isActive => {
    const values = await form.validateFields();
    if (!isActive()) throw new Error('权限已变更');
    const body = { ...values, name: values.name.trim(), aliases: (values.aliases ?? []).map(value => value.trim()), notes: values.notes ?? '', registry_version: registryVersion };
    return row ? outputPersonTypeApi.update(row.id, { ...body, version: row.version }) : outputPersonTypeApi.create(body);
  }, () => { onClose(); onSaved(); });
  return <Modal open title={row ? '编辑产出人员类型' : '新增产出人员类型'}
    onCancel={cancel} cancelText="取消" cancelButtonProps={{ disabled: mutation.pending }}
    closable={!mutation.pending} keyboard={!mutation.pending} mask={{ closable: false }}
    onOk={save} okText="保存类型" confirmLoading={mutation.pending}>
    {context}
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} description={isVersionConflict(mutation.error) ? '类型已更新。请记录修改，关闭窗口并刷新后重试。' : undefined} />}
    <Typography.Paragraph type="secondary">不可使用“内部”“外部”“项目汇总”等系统保留名称；曾用过的别名不能转给其他类型。修改名称不影响已有费率与历史记录。</Typography.Paragraph>
    <Form form={form} layout="vertical" disabled={mutation.pending} initialValues={row ?? { name: '', aliases: [], enabled: true, notes: '' }}>
      <Form.Item name="name" label="类型名称" rules={[{ required: true, whitespace: true, max: 64, message: '请填写类型名称，最多64个字符' }]}><Input maxLength={64} placeholder="请输入类型名称" /></Form.Item>
      <Form.Item name="aliases" label="别名" extra="输入后按回车添加，可填写多个；每项最多128个字符。" rules={[{ validator: (_, values: string[] = []) => values.every(value => value.trim().length > 0 && value.length <= 128) ? Promise.resolve() : Promise.reject(new Error('每个别名须为1至128个字符')) }]}><Select mode="tags" placeholder="请输入别名" tokenSeparators={['\n']} options={row?.aliases.map(value => ({ value, label: value }))} /></Form.Item>
      <Form.Item name="enabled" label="启用类型" valuePropName="checked"><Switch /></Form.Item>
      <Form.Item name="notes" label="备注"><Input.TextArea rows={3} placeholder="请输入备注" /></Form.Item>
      <Typography.Text type="secondary">停用后不能用于新记录，已有记录保留原识别。</Typography.Text>
    </Form>
  </Modal>;
}
