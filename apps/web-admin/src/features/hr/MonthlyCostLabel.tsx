import { useCallback, useState } from 'react';
import { Alert, Button, DatePicker, Input, Modal, Select, Space, Tag, Typography } from 'antd';
import dayjs from 'dayjs';
import { erpApi } from '../../shared/api/client';
import { ApiError, result, type Schema } from '../projects/api';
import { useMutation, useResource } from '../projects/useResource';
import { CostGradeTimelineDrawer } from './CostGradeTimelineDrawer';

type Label = NonNullable<Schema['PersonDetail']['monthly_cost_label']>;
export type MonthlyCostLabelDisplay = Pick<Label, 'label' | 'pending' | 'status'> | null | undefined;

export const FUNCTIONAL_OVERRIDE_WARNING =
  '该人员本月归属职能部门或缺少交付依据。职能岗位不做成本分级。请核对归属，仅在追溯历史交付错账时确认例外维护。';

export function MonthlyCostLabelValue({ record }: { record?: MonthlyCostLabelDisplay }) {
  if (record?.label) return <>{record.label}</>;
  if (record?.status === 'EXEMPT') return <Typography.Text type="secondary">无（职能豁免）</Typography.Text>;
  if (record?.status === 'CANCELLED') return <Tag>已取消（转出至职能）</Tag>;
  if (record?.pending || record?.status === 'PENDING') return <Tag color="warning">待补标签</Tag>;
  return <>—</>;
}

type Props = {
  personId: number;
  personName?: string;
  record: Label;
  options: string[];
  editable: boolean;
  showTimeline?: boolean;
  reload: () => void;
  deny: (error: Error) => void;
};

export function MonthlyCostLabel(props: Props) {
  const { record, editable, showTimeline = false, personId, personName } = props;
  const [editing, setEditing] = useState(false);
  const [timelineOpen, setTimelineOpen] = useState(false);

  if (!editing || !editable) {
    return (
      <>
        <Space wrap size={6}>
          <MonthlyCostLabelValue record={record} />
          {editable && (
            <Button type="link" size="small" style={{ paddingInline: 2 }} onClick={() => setEditing(true)}>
              {record.label ? '纠错' : '补填'}
            </Button>
          )}
          {showTimeline && (
            <Button type="link" size="small" style={{ paddingInline: 2 }} onClick={() => setTimelineOpen(true)}>
              查看变更时间轴
            </Button>
          )}
        </Space>
        {showTimeline && (
          <CostGradeTimelineDrawer
            open={timelineOpen}
            personId={personId}
            personName={personName}
            onClose={() => setTimelineOpen(false)}
          />
        )}
      </>
    );
  }
  return <LabelEditor {...props} close={() => setEditing(false)} />;
}

function LabelEditor({ personId, personName, record, options, reload, deny, close }: Props & { close: () => void }) {
  const [month, setMonth] = useState(record.month.slice(0, 7));
  const [selection, setSelection] = useState<string>();
  const [reason, setReason] = useState('');
  const [functionalConfirmOpen, setFunctionalConfirmOpen] = useState(false);
  const date = `${month}-01`;
  const validMonth = /^\d{4}-(0[1-9]|1[0-2])$/.test(month) && month >= '2026-12';
  const history = useResource(
    useCallback(
      (signal: AbortSignal) =>
        validMonth && date !== record.month
          ? result(
              erpApi.GET('/api/v1/hr/people/{person_id}/monthly-cost-label', {
                params: { path: { person_id: personId }, query: { month: date } },
                signal,
              }),
            )
          : Promise.resolve(undefined),
      [personId, record.month, date, validMonth],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const effective = date === record.month ? record : history.data?.month === date ? history.data : undefined;
  const selected = selection ?? effective?.label;
  const trimmedReason = reason.trim();
  const reasonValid = trimmedReason.length >= 5 && trimmedReason.length <= 200;

  const mutation = useMutation(deny);
  const isFunctionalConflict =
    mutation.error instanceof ApiError &&
    mutation.error.status === 409 &&
    mutation.error.message.includes('归属职能部门');
  const stale = mutation.error instanceof ApiError && mutation.error.status === 409 && !isFunctionalConflict;
  const needsConfirmation = Boolean(effective?.requires_functional_confirmation);
  const refresh = () => {
    setFunctionalConfirmOpen(false);
    close();
    reload();
  };

  async function submitSave(confirmFunctionalOverride = false) {
    if (!effective || !selected || !reasonValid) return;
    if (needsConfirmation && !confirmFunctionalOverride) {
      setFunctionalConfirmOpen(true);
      return;
    }
    try {
      await mutation.run(
        () =>
          result(
            erpApi.PUT('/api/v1/hr/people/{person_id}/monthly-cost-label', {
              params: { path: { person_id: personId } },
              body: {
                month: date,
                expected_version: effective.version,
                label: selected,
                reason: trimmedReason,
                ...(confirmFunctionalOverride ? { confirm_functional_override: true } : {}),
              },
            }),
          ),
        refresh,
      );
    } catch {
      // handled by mutation.error
    }
  }

  // Open strong confirmation modal when backend signals functional staff via field or 409 guard
  const showFunctionalConfirm = functionalConfirmOpen || isFunctionalConflict;

  return (
    <>
      <Space orientation="vertical" size={8} style={{ width: '100%' }}>
        <Space wrap>
          <DatePicker
            aria-label="生效月份"
            picker="month"
            format="YYYY-MM"
            placeholder="请选择生效月份"
            allowClear={false}
            value={month && dayjs(`${month}-01`).isValid() ? dayjs(`${month}-01`) : null}
            disabled={mutation.pending || stale}
            disabledDate={current => Boolean(current && current.isBefore(dayjs('2026-12-01'), 'month'))}
            style={{ width: 140 }}
            onChange={value => {
              setFunctionalConfirmOpen(false);
              setMonth(value ? value.format('YYYY-MM') : '');
              setSelection(undefined);
              setReason('');
              mutation.reset();
            }}
          />
          <Select
            aria-label="选择成本标签"
            placeholder="请选择成本级别"
            virtual={false}
            style={{ minWidth: 156 }}
            value={selected || undefined}
            onChange={val => {
              setFunctionalConfirmOpen(false);
              setSelection(val);
              mutation.reset();
            }}
            disabled={!effective || mutation.pending || stale}
            options={options.map(label => ({ value: label, label }))}
          />
          <Input
            aria-label="纠错原因"
            placeholder="必填：纠错或补填原因（5～200 字）"
            maxLength={200}
            style={{ minWidth: 240 }}
            disabled={!effective || mutation.pending || stale}
            value={reason}
            onChange={e => setReason(e.target.value)}
          />
          <Button
            type="primary"
            size="small"
            loading={mutation.pending}
            disabled={!effective || !selected || selected === effective.label || !reasonValid || stale}
            onClick={() => void submitSave(false)}
          >
            保存
          </Button>
          <Button size="small" disabled={mutation.pending} onClick={close}>
            取消
          </Button>
        </Space>
        {reason.length > 0 && !reasonValid && (
          <Typography.Text type="danger" style={{ fontSize: 12 }}>
            纠错原因须为 5～200 个字符
          </Typography.Text>
        )}
        {date !== record.month && history.error && (
          <Alert type="error" title={history.error.message} action={<Button onClick={history.reload}>重试</Button>} />
        )}
        {mutation.error && !isFunctionalConflict && (
          <Alert
            type="error"
            title={mutation.error.message}
            action={stale && <Button onClick={refresh}>刷新</Button>}
          />
        )}
      </Space>

      <Modal
        open={showFunctionalConfirm}
        title="职能人员例外维护二次确认"
        okText="确认例外维护"
        cancelText="取消"
        okButtonProps={{ danger: true }}
        confirmLoading={mutation.pending}
        mask={{ closable: false }}
        onCancel={() => {
          setFunctionalConfirmOpen(false);
          mutation.reset();
        }}
        onOk={() => {
          setFunctionalConfirmOpen(false);
          void submitSave(true);
        }}
      >
        <Alert
          type="warning"
          showIcon
          title={FUNCTIONAL_OVERRIDE_WARNING}
          description={`${personName || '该人员'} ${month} 的成本级别将从「${effective?.label || '无'}」调整为「${selected}」。本次操作将记入高敏审计日志。`}
        />
      </Modal>
    </>
  );
}
