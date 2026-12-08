import { Alert, Button, Form, Input, Modal, Select, Switch, Typography } from 'antd';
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
  const mutation = useTypeMutation(onDenied);
  const save = () => void mutation.run(async isActive => {
    const values = await form.validateFields();
    if (!isActive()) throw new Error('权限已变更');
    const body = { ...values, name: values.name.trim(), aliases: (values.aliases ?? []).map(value => value.trim()), notes: values.notes ?? '', registry_version: registryVersion };
    return row ? outputPersonTypeApi.update(row.id, { ...body, version: row.version }) : outputPersonTypeApi.create(body);
  }, () => { onClose(); onSaved(); });
  return <Modal open title={row ? '编辑产出人员类型' : '新增产出人员类型'} onCancel={mutation.pending ? undefined : onClose} footer={<Button type="primary" loading={mutation.pending} onClick={save}>保存类型</Button>}>
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} description={isVersionConflict(mutation.error) ? '类型已更新。请记录修改，关闭窗口并刷新后重试。' : undefined} />}
    <Typography.Paragraph type="secondary">名称、别名须完整匹配（忽略首尾空格及大小写）；禁用内部、外部、项目汇总及其英文保留字。曾用别名不可转给其他类型。</Typography.Paragraph>
    {row ? <Typography.Paragraph className="output-type-identity">系统编码：{row.code}<br />计费键：{row.billing_key}（改名后保持不变）</Typography.Paragraph> : <Typography.Paragraph type="secondary">系统编码与计费键在保存时自动生成。</Typography.Paragraph>}
    <Form form={form} layout="vertical" disabled={mutation.pending} initialValues={row ?? { name: '', aliases: [], enabled: true, notes: '' }}>
      <Form.Item name="name" label="类型名称" rules={[{ required: true, whitespace: true, max: 64, message: '请填写类型名称，最多64个字符' }]}><Input maxLength={64} /></Form.Item>
      <Form.Item name="aliases" label="别名" extra="输入后按回车添加，可填写多个；每项最多128个字符。" rules={[{ validator: (_, values: string[] = []) => values.every(value => value.trim().length > 0 && value.length <= 128) ? Promise.resolve() : Promise.reject(new Error('每个别名须为1至128个字符')) }]}><Select mode="tags" tokenSeparators={['\n']} options={row?.aliases.map(value => ({ value, label: value }))} /></Form.Item>
      <Form.Item name="enabled" label="启用类型" valuePropName="checked"><Switch /></Form.Item>
      <Form.Item name="notes" label="备注"><Input.TextArea rows={3} /></Form.Item>
      <Typography.Text type="secondary">停用后不能用于新记录，已有记录保留原识别。</Typography.Text>
    </Form>
  </Modal>;
}
