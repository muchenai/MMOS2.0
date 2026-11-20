import { useRef, useState } from 'react';
import { Alert, DatePicker, Form, Input, Modal, Radio, Select, Tag } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { useMutation } from '../projects/useResource';
import { schedulingApi, type Command, type Outcome, type Project, type Row } from './api';
import { label } from './labels';
import { eligibleTarget, targetActions } from './access';

export type Operation = { action: string; rows: Row[]; target?: number; onSuccess?: () => void };
type Values = {
  target?: number;
  original?: number;
  method?: string;
  starts?: Dayjs;
  ends?: Dayjs;
  approved?: boolean;
  reason?: string;
  evidence?: number[];
};
const needsStart = [
  'publish',
  'release_date',
  'transfer',
  'loan',
  'rest',
  'claim',
  'edit_transfer',
  'backfill',
];
export function SchedulingActionModal({
  operation,
  projects,
  close,
  saved,
  deny,
}: {
  operation: Operation;
  projects: Project[];
  close: () => void;
  saved: (outcomes: Outcome[], rows: Row[]) => void;
  deny: (error: Error) => void;
}) {
  const { action, rows, target } = operation;
  const [form] = Form.useForm<Values>();
  const mutation = useMutation(deny);
  const attempt = useRef<{ fingerprint: string; key: string } | null>(null);
  const [invalid, setInvalid] = useState('');
  const decide = action.startsWith('decide_'),
    backfill = action === 'backfill';
  const targetRequired = targetActions.includes(action);
  const method = Form.useWatch('method', form);
  const endRequired = action === 'loan' || (backfill && method === 'backfill_loan');
  const targets = projects.filter((p) => eligibleTarget(p, action, rows));
  const approved = Form.useWatch('approved', form);
  const evidence = rows[0].details?.filter((d) => !d.resolved && !d.pending) ?? [];
  const submit = (v: Values) => {
    const startsOn = v.starts?.format('YYYY-MM-DD');
    let verifiedThrough: string | undefined;
    if (backfill && v.method === 'backfill_transfer') {
      const selectedDates = evidence
        .filter((d) => v.evidence?.includes(d.evidence_id))
        .map((d) => d.work_date)
        .sort();
      if (!selectedDates.length) {
        setInvalid('请选择出勤证据');
        return;
      }
      if (startsOn && selectedDates[0] < startsOn) {
        setInvalid('开始日期不能晚于任一所选出勤日期');
        return;
      }
      verifiedThrough = selectedDates[selectedDates.length - 1];
    }
    const body: Command['rows'] = [];
    for (const row of rows) {
      const dest = projects.find((p) => p.id === v.target);
      const context = projects.find((p) => p.id === row.project_id);
      const targetCommand = ['transfer', 'loan', 'claim'].includes(action);
      const project = decide ? row.action_project_id : targetCommand ? dest?.id : row.project_id;
      const pm = decide
        ? row.action_pm_id
        : targetCommand
          ? dest?.pm_id
          : backfill || (row.historical && action.startsWith('cancel_'))
            ? row.manager_id
            : context?.pm_id;
      if (!row.person_id || !project || !pm) {
        setInvalid('办理项目或人员已失效，请关闭表单并刷新列表。');
        return;
      }
      body.push({
        person_id: row.person_id,
        project_id: project,
        represented_pm_id: pm,
        arrangement_id: row.arrangement_id,
        version: row.version,
        reason: v.reason?.trim() ?? '',
        original_project_id: backfill || (row.historical && action.startsWith('cancel_'))
          ? v.original
          : ['transfer', 'loan'].includes(action)
            ? row.project_id
            : undefined,
        release_id: row.kind === 'RELEASE' ? row.arrangement_id : undefined,
        new_project_id: action === 'edit_transfer' ? dest?.id : undefined,
        starts_on: startsOn,
        ends_on: endRequired ? v.ends?.format('YYYY-MM-DD') : undefined,
        verified_through: verifiedThrough,
        approved: v.approved,
        evidence_ids: v.evidence,
      });
    }
    const command = backfill ? v.method! : action;
    const fingerprint = JSON.stringify([command, body]);
    if (attempt.current?.fingerprint !== fingerprint)
      attempt.current = { fingerprint, key: createIdempotencyKey() };
    setInvalid('');
    void mutation.run(
      () => schedulingApi.action(command, { request_key: attempt.current!.key, rows: body }),
      (out) => {
        if (out.every((r) => r.error_code === 'PROJECT_BUSY')) {
          setInvalid('项目正在办理，请稍后再次确认。');
          return;
        }
        if (
          out.every((r) =>
            [
              'INVALID',
              'INVALID_DATES',
              'PAST_DATE',
              'INVALID_HISTORICAL_INTERVAL',
              'FUTURE_HISTORICAL_DATE',
            ].includes(r.error_code),
          )
        ) {
          setInvalid('请核对办理日期与所选证据后重新提交。');
          return;
        }
        if (out.length === rows.length && out.every((r) => r.status === 'SUCCEEDED')) operation.onSuccess?.();
        saved(out, rows);
      },
    );
  };
  const initialTarget = targets.some((p) => p.id === target)
    ? target
    : targets.length === 1
      ? targets[0].id
      : undefined;
  return (
    <Modal
      open
      title={label(action)}
      onCancel={close}
      onOk={() => form.submit()}
      confirmLoading={mutation.pending}
      cancelButtonProps={{ disabled: mutation.pending }}
      closable={!mutation.pending}
      mask={{ closable: false }}
      okText="确认办理"
    >
      <p>本次办理 {rows.length} 人</p>
      <div className="ps-review-people">
        {rows.map((r) => (
          <Tag key={r.key}>
            {r.name} · {r.employee_no} · {r.project_name}
          </Tag>
        ))}
      </div>
      {invalid && <Alert type="error" title={invalid} />}
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Form
        layout="vertical"
        form={form}
        onFinish={submit}
        initialValues={{
          target: initialTarget,
          approved: decide ? true : undefined,
          method: backfill ? 'backfill_loan' : undefined,
          original: rows[0].origin_choices?.length === 1 ? rows[0].origin_choices[0].id : undefined,
          starts:
            backfill || action === 'edit_transfer' || action === 'release_date'
              ? dayjs(rows[0].starts_on)
              : action === 'rest'
                ? dayjs(new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date()))
                : undefined,
          ends: backfill ? dayjs(rows[0].ends_on) : undefined,
          evidence: backfill ? evidence.map((d) => d.evidence_id) : undefined,
        }}
      >
        {targetRequired && (
          <Form.Item label="目标项目" name="target" rules={[{ required: true, message: '请选择目标项目' }]}>
            <Select options={targets.map((p) => ({ value: p.id, label: p.name }))} />
          </Form.Item>
        )}
        {backfill && (
          <>
            <Form.Item label="办理方式" name="method">
              <Radio.Group
                options={[
                  { value: 'backfill_transfer', label: '正式换项' },
                  { value: 'backfill_loan', label: '临时借调' },
                ]}
              />
            </Form.Item>
            <Form.Item label="实际用人项目">{rows[0].project_name}</Form.Item>
            <Form.Item
              label="历史所属项目"
              name="original"
              rules={[{ required: true, message: '请选择有历史工作依据的项目' }]}
            >
              <Select
                notFoundContent="历史工作项目待核实"
                options={rows[0].origin_choices?.map((p) => ({ value: p.id, label: p.name }))}
              />
            </Form.Item>
            <Form.Item
              name="evidence"
              label="实际出勤证据"
              rules={[{ required: true, message: '请选择出勤证据' }]}
            >
              <Select
                mode="multiple"
                options={evidence.map((d) => ({
                  value: d.evidence_id,
                  label: `${d.work_date} · ${d.attendance_hours} 小时`,
                }))}
              />
            </Form.Item>
          </>
        )}
        {needsStart.includes(action) && (
          <Form.Item
            label={
              action === 'claim'
                ? '恢复日期'
                : ['publish', 'release_date'].includes(action)
                  ? '预计可用日期'
                  : '开始 / 生效日期'
            }
            name="starts"
            rules={[{ required: true, message: '请选择日期' }]}
          >
            <DatePicker />
          </Form.Item>
        )}
        {endRequired && (
          <Form.Item
            label={backfill ? '核实截止日期（含当日）' : '预计归还日期（含当日）'}
            name="ends"
            preserve={false}
            dependencies={['starts']}
            rules={[
              { required: true, message: '请选择截止日期' },
              ({ getFieldValue }) => ({
                validator: (_, value: Dayjs | undefined) =>
                  value && value.isBefore(getFieldValue('starts'), 'day')
                    ? Promise.reject(new Error('截止日期不能早于开始日期'))
                    : Promise.resolve(),
              }),
            ]}
          >
            <DatePicker />
          </Form.Item>
        )}
        {decide && (
          <Form.Item label="确认意见" name="approved">
            <Radio.Group
              options={[
                { value: true, label: '同意' },
                { value: false, label: '拒绝' },
              ]}
            />
          </Form.Item>
        )}
        {decide && approved === false && (
          <Form.Item
            name="reason"
            label="拒绝原因（最多 1000 字）"
            rules={[{ required: true, whitespace: true, message: '请填写拒绝原因' }]}
          >
            <Input.TextArea maxLength={1000} showCount />
          </Form.Item>
        )}
      </Form>
    </Modal>
  );
}
