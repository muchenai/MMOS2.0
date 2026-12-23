import { useCallback, useEffect, useMemo, useState } from 'react';
import { Alert, Button, Checkbox, DatePicker, Descriptions, Form, Input, Select, Space } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { api, type Schema } from '../projects/api';
import { useMutation, useResource } from '../projects/useResource';
import { employmentTypeLabel, onboardingEmploymentTypeOptions } from './employmentTypeLabels';

const employmentTypeOptions = onboardingEmploymentTypeOptions;

type FormValues = Omit<Schema['HistoricalPersonInput'], 'employee_no' | 'hire_date' | 'assignment_date'> & {
  hire_date?: Dayjs | string;
  assignment_date?: Dayjs | string;
};

function toDayjsDate(value?: Dayjs | string | null): Dayjs | undefined {
  if (!value) return undefined;
  const parsed = dayjs.isDayjs(value) ? value : dayjs(value);
  return parsed.isValid() ? parsed : undefined;
}

function toIsoDate(value?: Dayjs | string | null): string {
  if (!value) return '';
  if (dayjs.isDayjs(value)) return value.format('YYYY-MM-DD');
  return String(value);
}

function uniqueMatchId<T extends { id: number; name: string }>(items: T[], target?: string | null): number | undefined {
  const normalized = target?.trim();
  if (!normalized) return undefined;
  const matches = items.filter(item => item.name.trim() === normalized);
  return matches.length === 1 ? matches[0].id : undefined;
}

export function HistoricalPersonImport({
  employeeNo,
  evidence,
  onImported,
}: {
  employeeNo: string;
  evidence?: Schema['HistoricalPersonSourceEvidence'] | null;
  onImported: (id: number) => void;
}) {
  const [form] = Form.useForm<FormValues>();
  const mutation = useMutation();
  const optionsState = useResource(
    useCallback((signal: AbortSignal) => api.historicalPersonOptions(signal), []),
    { refreshOnPermissionsChanged: true },
  );
  const [confirmation, setConfirmation] = useState<{
    input: Schema['HistoricalPersonInput'];
    preview: Schema['HistoricalPersonPreview'];
  }>();

  const companies = useMemo(() => optionsState.data?.companies ?? [], [optionsState.data]);
  const allDepartments = useMemo(() => optionsState.data?.departments ?? [], [optionsState.data]);
  const allPositions = useMemo(() => optionsState.data?.positions ?? [], [optionsState.data]);

  const selectedCompanyId = Form.useWatch('company_id', form);
  const selectedDepartmentId = Form.useWatch('department_id', form);

  const departments = useMemo(
    () => selectedCompanyId ? allDepartments.filter(item => item.company_id === selectedCompanyId) : allDepartments,
    [allDepartments, selectedCompanyId],
  );
  const positions = useMemo(
    () => allPositions.filter(item => {
      if (selectedCompanyId && item.company_id !== selectedCompanyId) return false;
      if (selectedDepartmentId && item.department_id != null && item.department_id !== selectedDepartmentId) return false;
      return true;
    }),
    [allPositions, selectedCompanyId, selectedDepartmentId],
  );

  useEffect(() => {
    if (!optionsState.data) return;
    const current = form.getFieldsValue();
    const patch: Partial<FormValues> = {};
    let nextCompanyId: number | undefined = current.company_id;
    if (!nextCompanyId) {
      nextCompanyId = uniqueMatchId(companies, evidence?.company_name)
        ?? (companies.length === 1 ? companies[0].id : undefined);
      if (nextCompanyId) patch.company_id = nextCompanyId;
    }
    const scopedDepartments = nextCompanyId
      ? allDepartments.filter(item => item.company_id === nextCompanyId)
      : allDepartments;
    let nextDeptId: number | undefined = current.department_id;
    if (!nextDeptId) {
      nextDeptId = uniqueMatchId(scopedDepartments, evidence?.department_name);
      if (nextDeptId) patch.department_id = nextDeptId;
    }
    if (!current.position_id && nextDeptId) {
      const scopedPositions = allPositions.filter(
        item => (!nextCompanyId || item.company_id === nextCompanyId)
          && (item.department_id == null || item.department_id === nextDeptId),
      );
      const matchedPos = uniqueMatchId(scopedPositions, evidence?.position_name);
      if (matchedPos) patch.position_id = matchedPos;
    }
    if (Object.keys(patch).length > 0) {
      form.setFieldsValue(patch);
    }
  }, [optionsState.data, companies, allDepartments, allPositions, evidence, form]);

  const verifiedEvidence = evidence?.status === 'verified' ? evidence : null;

  return (
    <Space orientation="vertical" size="middle" style={{ width: '100%' }}>
      {optionsState.error && (
        <Alert
          type="error"
          showIcon
          title="组织与岗位选项读取失败"
          description={optionsState.error.message}
          action={<Button size="small" onClick={optionsState.reload}>重试</Button>}
        />
      )}
      <Form<FormValues>
        form={form}
        layout="vertical"
        disabled={mutation.pending}
        initialValues={{
          name: verifiedEvidence?.name ?? undefined,
          employment_type: verifiedEvidence?.employment_type ?? undefined,
          hire_date: toDayjsDate(verifiedEvidence?.hire_date),
          assignment_date: toDayjsDate(verifiedEvidence?.hire_date),
          source_reference: verifiedEvidence?.source_reference ?? undefined,
          account_evidence_reference: verifiedEvidence?.account_evidence_reference ?? undefined,
        }}
        onValuesChange={() => setConfirmation(undefined)}
        onFinish={values => {
          const input: Schema['HistoricalPersonInput'] = {
            ...values,
            hire_date: toIsoDate(values.hire_date),
            assignment_date: toIsoDate(values.assignment_date),
            employee_no: employeeNo,
          };
          void mutation.run(() => api.previewHistoricalPerson(input), preview => setConfirmation({ input, preview }));
        }}
      >
        <Form.Item name="name" label="已核验姓名" rules={[{ required: true, whitespace: true, message: '请输入姓名' }]}>
          <Input maxLength={128} readOnly={!!verifiedEvidence?.name} />
        </Form.Item>
        <Form.Item name="employment_type" label="原用工类型" rules={[{ required: true, message: '请选择原用工类型' }]}>
          <Select placeholder="请选择用工类型" options={employmentTypeOptions} />
        </Form.Item>
        <Form.Item name="company_id" label="所属公司" rules={[{ required: true, message: '请选择所属公司' }]}>
          <Select
            showSearch
            optionFilterProp="label"
            loading={optionsState.loading}
            placeholder="请选择公司"
            options={companies.map(item => ({ value: item.id, label: item.name }))}
            onChange={() => {
              form.setFieldsValue({ department_id: undefined, position_id: undefined });
            }}
          />
        </Form.Item>
        <Form.Item name="department_id" label="所属部门" rules={[{ required: true, message: '请选择所属部门' }]}>
          <Select
            showSearch
            optionFilterProp="label"
            loading={optionsState.loading}
            placeholder="请选择部门"
            options={departments.map(item => ({ value: item.id, label: item.name }))}
            onChange={() => {
              form.setFieldsValue({ position_id: undefined });
            }}
          />
        </Form.Item>
        <Form.Item name="position_id" label="当前岗位" rules={[{ required: true, message: '请选择当前岗位' }]}>
          <Select
            showSearch
            optionFilterProp="label"
            loading={optionsState.loading}
            placeholder="请选择岗位"
            options={positions.map(item => ({ value: item.id, label: item.name }))}
          />
        </Form.Item>
        <Form.Item name="hire_date" label="原入职日期" rules={[{ required: true, message: '请选择原入职日期' }]}>
          <DatePicker aria-label="原入职日期" placeholder="请选择原入职日期" style={{ width: '100%' }} />
        </Form.Item>
        <Form.Item name="assignment_date" label="当前任职的原生效日期" rules={[{ required: true, message: '请选择当前任职的原生效日期' }]}>
          <DatePicker aria-label="当前任职的原生效日期" placeholder="请选择当前任职的原生效日期" style={{ width: '100%' }} />
        </Form.Item>
        <Form.Item name="source_reference" label="历史来源记录编号" rules={[{ required: true, whitespace: true, message: '请填写历史来源记录编号' }]}>
          <Input maxLength={128} readOnly={!!verifiedEvidence?.source_reference} />
        </Form.Item>
        <Form.Item name="account_evidence_reference" label="企业账号核对记录编号" rules={[{ required: true, whitespace: true, message: '请填写企业账号核对记录编号' }]}>
          <Input maxLength={128} readOnly={!!verifiedEvidence?.account_evidence_reference} />
        </Form.Item>
        <Form.Item name="confirmed_prelaunch_employment" valuePropName="checked" rules={[{
          validator: (_, value) => value === true ? Promise.resolve() : Promise.reject(new Error('请先核验历史资料')),
        }]}>
          <Checkbox>已核验身份、企业账号和历史任职，确认上线前已在职且当前任职有效</Checkbox>
        </Form.Item>
        <Button htmlType="submit" loading={mutation.pending && !confirmation}>预览补录</Button>
      </Form>
      {confirmation && (
        <Space orientation="vertical" style={{ width: '100%' }}>
          <Descriptions size="small" bordered column={1} items={[
            { key: 'person', label: '人员', children: `${confirmation.input.employee_no} ${confirmation.input.name}` },
            { key: 'employment_type', label: '用工类型', children: employmentTypeLabel(confirmation.input.employment_type) || confirmation.input.employment_type },
            { key: 'assignment', label: '任职', children: `${confirmation.preview.company} / ${confirmation.preview.department} / ${confirmation.preview.position}` },
            { key: 'dates', label: '入职／任职日期', children: `${confirmation.input.hire_date} / ${confirmation.input.assignment_date}` },
            { key: 'source', label: '核验依据', children: `${confirmation.input.source_reference} · ${confirmation.input.account_evidence_reference}` },
          ]} />
          <Button type="primary" loading={mutation.pending} onClick={() => void mutation.run(
            () => api.applyHistoricalPerson({ ...confirmation.input, preview_token: confirmation.preview.preview_token }),
            result => onImported(result.person_id),
          )}>确认补录</Button>
        </Space>
      )}
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
    </Space>
  );
}
