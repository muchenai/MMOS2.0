import { useRef, useState } from 'react';
import { Alert, Button, DatePicker, Form, Input, Modal, Radio, Select, Space, Tag } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { useMutation } from '../projects/useResource';
import { schedulingApi, type Command, type Outcome, type Project, type Row } from './api';
import { label } from './labels';
import { eligibleTarget, targetActions, usageActions } from './access';

export type Operation = { action: string; rows: Row[]; target?: number; onSuccess?: () => void };
type DecisionValue = { approved?: boolean; reason?: string };
type Values = {
  target?: number;
  original?: number;
  method?: string;
  usage?: string;
  starts?: Dayjs;
  ends?: Dayjs;
  approved?: boolean;
  reason?: string;
  decisions?: Record<string, DecisionValue>;
  evidence?: number[];
};
const needsStart = [
  'publish',
  'release_date',
  'transfer',
  'loan',
  'pick',
  'rest',
  'claim',
  'edit_transfer',
  'backfill',
];
const shanghaiToday = () =>
  dayjs(new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date()));
const usageHints: Record<string, string> = {
  transfer: '审批通过并生效后，此人的管理 PM 变更为目标项目 PM。',
  loan: '短期使用到期不会自动结束，须由你或本项目 PA 主动归还；归还前不能再安排此人。',
};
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
    backfill = action === 'backfill',
    // 发起调配时在弹窗中选择长期（transfer）或短期（loan）使用。
    pick = action === 'pick';
  const usages = usageActions.filter((a) => rows.every((r) => r.actions.includes(a)));
  const targetRequired = targetActions.includes(action);
  const method = Form.useWatch('method', form);
  const usage = Form.useWatch('usage', form);
  const watchedStarts = Form.useWatch('starts', form);
  const watchedEnds = Form.useWatch('ends', form);
  const effective = pick ? usage : action;
  const endRequired = effective === 'loan' || (backfill && method === 'backfill_loan');
  const plannedDays =
    endRequired && watchedStarts && watchedEnds && !watchedEnds.isBefore(watchedStarts, 'day')
      ? watchedEnds.startOf('day').diff(watchedStarts.startOf('day'), 'day') + 1
      : null;
  const targets = projects.filter((p) => eligibleTarget(p, action, rows));
  const noValidTarget = targetRequired && targets.length === 0;
  const multiDecide = decide && rows.length > 1;
  const approved = Form.useWatch('approved', form);
  const decisions = Form.useWatch('decisions', form);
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
    const command = backfill ? v.method! : pick ? v.usage! : action;
    const targetCommand = ['transfer', 'loan', 'claim'].includes(command);
    const body: Command['rows'] = [];
    for (const row of rows) {
      const dest = projects.find((p) => p.id === v.target);
      const context = projects.find((p) => p.id === row.project_id);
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
      const rowDecision = multiDecide ? v.decisions?.[row.key] : undefined;
      const rowApproved = multiDecide ? rowDecision?.approved : v.approved;
      const rowReason = multiDecide ? (rowDecision?.reason ?? '') : (v.reason ?? '');
      body.push({
        person_id: row.person_id,
        project_id: project,
        represented_pm_id: pm,
        arrangement_id: row.arrangement_id,
        version: row.version,
        reason: rowReason.trim(),
        original_project_id: backfill || (row.historical && action.startsWith('cancel_'))
          ? v.original
          : usageActions.includes(command)
            ? row.project_id
            : undefined,
        release_id: row.kind === 'RELEASE' ? row.arrangement_id : undefined,
        new_project_id: action === 'edit_transfer' ? dest?.id : undefined,
        starts_on: startsOn,
        ends_on: endRequired ? v.ends?.format('YYYY-MM-DD') : undefined,
        verified_through: verifiedThrough,
        approved: rowApproved,
        evidence_ids: v.evidence,
      });
    }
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
        if (out.length > 0 && out.every((r) => r.error_code === 'FORBIDDEN')) {
          saved(out, rows);
          return;
        }
        if (out.length > 0 && out.every((r) => r.status !== 'SUCCEEDED')) {
          const detailLines = out.map((r) => {
            const personName =
              r.error_code === 'FORBIDDEN'
                ? '权限或范围校验未通过'
                : (rows.find((row) => row.person_id === r.person_id)?.name ?? String(r.person_id));
            const reason = r.error_code ? label(r.error_code) : label(r.status);
            const conflictText = r.conflict
              ? `（冲突安排：${label(r.conflict.kind)} · ${r.conflict.project_name} · ${[r.conflict.starts_on, r.conflict.ends_on].filter(Boolean).join(' 至 ')}）`
              : '';
            return `${personName}：${reason}${conflictText}`;
          });
          setInvalid(detailLines.join('；'));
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
  const today = shanghaiToday();
  const setAllDecisions = (value: boolean) => {
    const next: Record<string, DecisionValue> = {};
    for (const row of rows) {
      next[row.key] = { approved: value, reason: value ? '' : (form.getFieldValue(['decisions', row.key, 'reason']) ?? '') };
    }
    form.setFieldValue('decisions', next);
  };
  const initialDecisions = multiDecide
    ? Object.fromEntries(rows.map((r) => [r.key, { approved: true, reason: '' }]))
    : undefined;
  return (
    <Modal
      open
      title={label(action)}
      onCancel={close}
      onOk={() => form.submit()}
      confirmLoading={mutation.pending}
      okButtonProps={{ disabled: noValidTarget || (pick && !usages.length) }}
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
      {action === 'withdraw' && (
        <Alert
          type="info"
          title="取消预计释放后，人员仍保留在原项目与原 PM 名下，已提交的长期/短期使用申请将继续保留待审批状态。"
        />
      )}
      {noValidTarget && <Alert type="warning" title="无有效接收项目，无法发起办理。" />}
      {pick && <Alert type="info" title="跨 PM 需原 PM 或其项目 PA 审批；PA 办理后会通知原 PM。" />}
      {pick && !usages.length && <Alert type="warning" title="所选人员可用的使用方式不同，请分开办理。" />}
      {action === 'return' && <Alert type="info" title="归还当日仍计入短期使用，此人次日回到原项目。" />}
      <Form
        layout="vertical"
        form={form}
        onFinish={submit}
        initialValues={{
          target: initialTarget,
          approved: decide && !multiDecide ? true : undefined,
          decisions: initialDecisions,
          method: backfill ? 'backfill_loan' : undefined,
          usage: pick && usages.length === 1 ? usages[0] : undefined,
          original: rows[0].origin_choices?.length === 1 ? rows[0].origin_choices[0].id : undefined,
          starts:
            backfill || action === 'edit_transfer' || action === 'release_date'
              ? dayjs(rows[0].starts_on)
              : action === 'rest'
                ? today
                : undefined,
          ends: backfill ? dayjs(rows[0].ends_on) : undefined,
          evidence: backfill ? evidence.map((d) => d.evidence_id) : undefined,
        }}
      >
        {targetRequired && (
          <Form.Item label="目标项目" name="target" rules={[{ required: true, message: '请选择目标项目' }]}>
            <Select notFoundContent="无有效接收项目" options={targets.map((p) => ({ value: p.id, label: p.name }))} />
          </Form.Item>
        )}
        {pick && (
          <Form.Item
            label="使用方式"
            name="usage"
            rules={[{ required: true, message: '请选择使用方式' }]}
            extra={usage ? usageHints[usage] : undefined}
          >
            <Radio.Group
              options={usageActions.map((value) => ({
                value,
                label: label(value === 'transfer' ? 'TRANSFER' : 'SECONDMENT'),
                disabled: !usages.includes(value),
              }))}
            />
          </Form.Item>
        )}
        {action === 'transfer' && (
          <Form.Item label="使用方式" extra="在同一 PM 名下调整所属项目。">
            {label('TRANSFER')}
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
        {needsStart.includes(action) &&
          (['publish', 'release_date'].includes(action) ? (
            <Form.Item
              label="预计可用日期"
              name="starts"
              rules={[{ required: true, message: '请选择日期' }]}
              extra="从这一天起，其他 PM 可在可用人员中申请使用此人。"
            >
              <DatePicker
                presets={[
                  { label: '1 周后', value: today.add(1, 'week') },
                  { label: '2 周后', value: today.add(2, 'week') },
                  { label: '1 个月后', value: today.add(1, 'month') },
                ]}
              />
            </Form.Item>
          ) : (
            <Form.Item
              label={action === 'claim' ? '恢复日期' : '开始 / 生效日期'}
              name="starts"
              rules={[{ required: true, message: '请选择日期' }]}
            >
              <DatePicker />
            </Form.Item>
          ))}
        {endRequired && (
          <>
            <Form.Item
              label={backfill ? '核实截止日期（含当日）' : '计划使用至（含当日）'}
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
            <Form.Item label="预计日历天数">
              <span>
                {plannedDays !== null
                  ? `共 ${plannedDays} 天（含首尾日历日，仅作计划展示，不折算出勤工时）`
                  : '选择开始日期与截止日期后自动计算（含首尾日历日，不折算出勤工时）'}
              </span>
            </Form.Item>
          </>
        )}
        {decide && !multiDecide && (
          <Form.Item label="确认意见" name="approved">
            <Radio.Group
              options={[
                { value: true, label: '同意' },
                { value: false, label: '拒绝' },
              ]}
            />
          </Form.Item>
        )}
        {decide && !multiDecide && approved === false && (
          <Form.Item
            name="reason"
            label="拒绝原因（最多 1000 字）"
            rules={[{ required: true, whitespace: true, message: '请填写拒绝原因' }]}
          >
            <Input.TextArea maxLength={1000} showCount />
          </Form.Item>
        )}
        {multiDecide && (
          <div className="ps-batch-decisions">
            <Space className="ps-batch-decisions-toolbar" size="small">
              <span>逐人确认意见：</span>
              <Button size="small" onClick={() => setAllDecisions(true)}>
                全部同意
              </Button>
              <Button size="small" onClick={() => setAllDecisions(false)}>
                全部拒绝
              </Button>
            </Space>
            {rows.map((r) => {
              const rowApproved = decisions?.[r.key]?.approved ?? true;
              return (
                <div key={r.key} className="ps-batch-decision-row">
                  <div className="ps-batch-decision-head">
                    <strong>
                      {r.name} · {r.employee_no || '未记录'} · {r.project_name}
                    </strong>
                    <Form.Item
                      name={['decisions', r.key, 'approved']}
                      rules={[{ required: true, message: '请选择确认意见' }]}
                      style={{ marginBottom: 0 }}
                    >
                      <Radio.Group
                        aria-label={`${r.name}确认意见`}
                        options={[
                          { value: true, label: '同意' },
                          { value: false, label: '拒绝' },
                        ]}
                      />
                    </Form.Item>
                  </div>
                  {rowApproved === false && (
                    <Form.Item
                      name={['decisions', r.key, 'reason']}
                      label={`${r.name}拒绝原因（最多 1000 字）`}
                      rules={[{ required: true, whitespace: true, message: `请填写${r.name}的拒绝原因` }]}
                      style={{ marginBottom: 0, marginTop: 8 }}
                    >
                      <Input.TextArea maxLength={1000} showCount rows={2} />
                    </Form.Item>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </Form>
    </Modal>
  );
}
