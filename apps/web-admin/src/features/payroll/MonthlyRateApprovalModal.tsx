import { useState } from 'react';
import { Alert, Form, Input, Modal, Space, Typography } from 'antd';
import { createUuid } from '../../shared/api/idempotencyKey';
import { ApiError } from '../projects/api';
import { monthlyTrialApi, type RateSegment, type TrialRow } from './monthlyTrialApi';
import type { OnPayrollDenied } from './monthlyTrialRequests';

type FormValues = {
  source_ref: string;
  reason: string;
  paid_days: Record<string, string>;
};

export function MonthlyRateApprovalModal({
  row,
  month,
  onClose,
  onReload,
  onDenied,
}: {
  row: TrialRow;
  month: string;
  onClose: () => void;
  onReload: () => void;
  onDenied: OnPayrollDenied;
}) {
  const [form] = Form.useForm<FormValues>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [key, setKey] = useState(createUuid);
  const segments: RateSegment[] = row.rate_segments ?? [];
  const totalPaid = row.columns.O ?? '—';

  async function save() {
    if (busy) return;
    let values: FormValues;
    try {
      values = await form.validateFields();
    } catch {
      return;
    }
    setBusy(true);
    setError('');
    try {
      const paid_days = Object.fromEntries(
        segments.map(seg => [seg.segment_key, String(values.paid_days?.[seg.segment_key] ?? '0').trim()]),
      );
      await monthlyTrialApi.saveRateApproval(row.person_id, {
        month,
        expected_version: row.rate_approval_version ?? 0,
        idempotency_key: key,
        mode: 'REGULAR',
        source_ref: values.source_ref.trim(),
        reason: values.reason.trim(),
        paid_days,
      });
      onReload();
    } catch (e) {
      if (e instanceof ApiError && [401, 403].includes(e.status)) {
        onDenied(e);
        onClose();
      } else {
        setError(e instanceof Error ? e.message : '分段计薪核定保存失败');
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      title={`分段计薪核定 · ${row.name}（${row.employee_no}）`}
      width={620}
      onCancel={() => !busy && onClose()}
      onOk={() => void save()}
      confirmLoading={busy}
      okText="保存分段核定"
    >
      <Space orientation="vertical" style={{ width: '100%' }}>
        <Alert
          type="info"
          showIcon
          title={`本月封口总计薪天数 O = ${totalPaid} 天`}
          description="各段核定计薪天数之和须等于本月总计薪天数，且不超过各段上限。考勤、企业日历或薪档变动后需重新核定。"
        />
        {error && <Alert type="error" showIcon title={error} />}
        <Form
          form={form}
          layout="vertical"
          initialValues={{
            source_ref: `RATE-${month}-${row.person_id}`,
            reason: '',
            paid_days: Object.fromEntries(segments.map(seg => [seg.segment_key, '0'])),
          }}
          onValuesChange={() => setKey(createUuid())}
        >
          <Form.Item
            name="source_ref"
            label="核定依据编号"
            rules={[
              { required: true, message: '请填写核定依据编号' },
              { pattern: /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/, message: '仅限字母、数字及 . _ : -' },
            ]}
          >
            <Input autoComplete="off" maxLength={128} />
          </Form.Item>
          {segments.map(seg => (
            <Form.Item
              key={seg.segment_key}
              name={['paid_days', seg.segment_key]}
              label={`V${seg.version_no}（${seg.starts_on} ~ ${seg.ends_on}，可计薪上限 ${seg.paid_capacity} 天）`}
              rules={[
                { required: true, message: '请填写该段核定计薪天数（无出勤填 0）' },
                { pattern: /^(?:0|[1-9][0-9]?)(?:\.[0-9]{1,4})?$/, message: '请输入非负数字，最多 4 位小数' },
              ]}
            >
              <Input autoComplete="off" />
            </Form.Item>
          ))}
          <Form.Item name="reason" label="核定说明" rules={[{ required: true, message: '请填写核定事由' }]}>
            <Input.TextArea rows={2} maxLength={500} placeholder="请说明各段考勤与假期分布核实情况" />
          </Form.Item>
          <Typography.Text type="secondary">提交后由服务端按封口考勤与各段薪资标准重新计算基础薪资。</Typography.Text>
        </Form>
      </Space>
    </Modal>
  );
}
