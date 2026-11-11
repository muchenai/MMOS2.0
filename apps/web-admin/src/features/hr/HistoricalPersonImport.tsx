import { useState } from 'react';
import { Alert, Button, Checkbox, Descriptions, Form, Input, InputNumber, Space } from 'antd';
import { api, type Schema } from '../projects/api';
import { useMutation } from '../projects/useResource';

export function HistoricalPersonImport({ employeeNo, onImported }: { employeeNo: string; onImported: (id: number) => void }) {
  const mutation = useMutation();
  const [confirmation, setConfirmation] = useState<{
    input: Schema['HistoricalPersonInput'];
    preview: Schema['HistoricalPersonPreview'];
  }>();
  return <>
    <Form<Omit<Schema['HistoricalPersonInput'], 'employee_no'>>
      layout="vertical"
      disabled={mutation.pending}
      onValuesChange={() => setConfirmation(undefined)}
      onFinish={values => {
        const input = { ...values, employee_no: employeeNo };
        void mutation.run(() => api.previewHistoricalPerson(input), preview => setConfirmation({ input, preview }));
      }}
    >
      <Form.Item name="name" label="已核验姓名" rules={[{ required: true }]}><Input maxLength={128} /></Form.Item>
      <Form.Item name="employment_type" label="原用工类型编码" rules={[{ required: true }]}><Input maxLength={32} /></Form.Item>
      {([['company_id', '公司 ID'], ['department_id', '部门 ID'], ['position_id', '岗位 ID']] as const).map(([name, label]) =>
        <Form.Item key={name} name={name} label={label} rules={[{ required: true }]}><InputNumber min={1} precision={0} /></Form.Item>
      )}
      <Form.Item name="hire_date" label="原入职日期" rules={[{ required: true }]}><Input type="date" /></Form.Item>
      <Form.Item name="assignment_date" label="当前任职的原生效日期" rules={[{ required: true }]}><Input type="date" /></Form.Item>
      <Form.Item name="source_reference" label="历史来源记录编号" rules={[{ required: true }]}><Input maxLength={128} /></Form.Item>
      <Form.Item name="account_evidence_reference" label="企业账号核对记录编号" rules={[{ required: true }]}><Input maxLength={128} /></Form.Item>
      <Form.Item name="confirmed_prelaunch_employment" valuePropName="checked" rules={[{
        validator: (_, value) => value === true ? Promise.resolve() : Promise.reject(new Error('请先核验历史资料')),
      }]}>
        <Checkbox>已核验身份、企业账号和历史任职，确认上线前已在职且当前任职有效</Checkbox>
      </Form.Item>
      <Button htmlType="submit" loading={mutation.pending && !confirmation}>预览补录</Button>
    </Form>
    {confirmation && <Space orientation="vertical">
      <Descriptions column={1} items={[
        { key: 'person', label: '人员', children: `${confirmation.input.employee_no} ${confirmation.input.name}` },
        { key: 'assignment', label: '任职', children: `${confirmation.preview.company} / ${confirmation.preview.department} / ${confirmation.preview.position}` },
        { key: 'dates', label: '入职／任职日期', children: `${confirmation.input.hire_date} / ${confirmation.input.assignment_date}` },
      ]} />
      <Button type="primary" loading={mutation.pending} onClick={() => void mutation.run(
        () => api.applyHistoricalPerson({ ...confirmation.input, preview_token: confirmation.preview.preview_token }),
        result => onImported(result.person_id),
      )}>确认补录</Button>
    </Space>}
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
  </>;
}
