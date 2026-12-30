import { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Descriptions,
  Drawer,
  Form,
  Input,
  Modal,
  Space,
  Table,
  Tag,
  Tooltip,
  Typography,
  type TableColumnsType,
} from 'antd';
import dayjs from 'dayjs';
import { FilterPanel, MonthInput } from '@mmos/ui';
import { formatFixedTwoDecimals } from '../../shared/presentation/formatAmount';
import { ApiError } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import {
  costGradeCenterApi,
  formatIntegerMoney,
  formatMoneyDisplay,
  MEDIAN_UNIT_LABELS,
  type CostGradeStandardDraftItemIn,
  type CostGradeStandardItemOut,
} from './costGradeCenterApi';
import { CostGradeStandardEditDrawer } from './CostGradeStandardEditDrawer';
import { CostGradeReevaluationModal } from './CostGradeReevaluationModal';

function GradeRateEditor({
  grade,
  month,
  close,
  reload,
  deny,
}: {
  grade: CostGradeStandardItemOut;
  month: string;
  close: () => void;
  reload: () => void;
  deny: (error: Error) => void;
}) {
  const [amount, setAmount] = useState(grade.daily_rate ?? '');
  const mutation = useMutation(deny);
  const valid = /^\d{1,10}(?:\.\d{1,2})?$/.test(amount) && Number(amount) > 0;
  const stale = mutation.error instanceof ApiError && mutation.error.status === 409;
  return (
    <Modal
      open
      title={`${grade.label} · ${month} 改价`}
      okText="确认改价"
      cancelText="取消"
      onCancel={close}
      closable={!mutation.pending}
      mask={{ closable: false }}
      keyboard={!mutation.pending}
      cancelButtonProps={{ disabled: mutation.pending }}
      confirmLoading={mutation.pending}
      okButtonProps={{ disabled: !valid || stale }}
      onOk={() =>
        void mutation.run(
          () => costGradeCenterApi.saveGradeRate(grade.label, month, amount, grade.rate_version),
          reload,
        )
      }
    >
      <Form layout="vertical">
        <Form.Item
          label="日成本"
          htmlFor="grade-daily-rate"
          validateStatus={amount && !valid ? 'error' : undefined}
          help={amount && !valid ? '日成本须为大于 0 且最多两位小数的金额' : undefined}
        >
          <Input
            id="grade-daily-rate"
            placeholder="请输入大于 0 的金额，最多两位小数"
            value={amount}
            onChange={e => setAmount(e.target.value)}
            inputMode="decimal"
            suffix="元/人天"
            disabled={mutation.pending || stale}
          />
        </Form.Item>
      </Form>
      <p>日价变更后，将重算该级别整月应计成本及后续沿用月份，更新相关项目。</p>
      {mutation.error && (
        <Alert
          type="error"
          title={mutation.error.message}
          action={stale && <Button onClick={reload}>刷新</Button>}
        />
      )}
    </Modal>
  );
}

export function CostGradeRates({
  month,
  onMonthChange,
  allowMonthSelection,
  openHistory,
  canViewSalary = false,
}: {
  month?: string;
  onMonthChange?: (nextMonth: string) => void;
  allowMonthSelection: boolean;
  openHistory?: () => void;
  canViewSalary?: boolean;
}) {
  const [internalMonth, setInternalMonth] = useState<string | undefined>(undefined);
  const controlledMonth = onMonthChange ? month : internalMonth;
  const setMonthValue = useCallback(
    (next: string) => {
      if (onMonthChange) onMonthChange(next);
      else setInternalMonth(next);
    },
    [onMonthChange],
  );

  const [editingRate, setEditingRate] = useState<CostGradeStandardItemOut>();
  const [personaItem, setPersonaItem] = useState<CostGradeStandardItemOut>();
  const [standardEditor, setStandardEditor] = useState<{
    open: boolean;
    label?: string;
    mode: 'metadata' | 'bands';
  }>({ open: false, mode: 'metadata' });
  const [reevalState, setReevalState] = useState<{
    open: boolean;
    mode: 'RULE_CHANGE' | 'CUTOVER_CALIBRATION';
    targetMonth?: string;
    draftStandards?: CostGradeStandardDraftItemIn[];
  }>({ open: false, mode: 'CUTOVER_CALIBRATION' });

  useEffect(() => {
    const close = () => {
      setEditingRate(undefined);
      setStandardEditor({ open: false, mode: 'metadata' });
      setReevalState(prev => ({ ...prev, open: false }));
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, close);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close);
  }, []);

  const state = useResource(
    useCallback((signal: AbortSignal) => costGradeCenterApi.standards(controlledMonth, signal), [controlledMonth]),
    { refreshOnPermissionsChanged: true },
  );
  const page = state.data;
  const selectedMonth = controlledMonth ?? page?.month ?? '2026-12';
  const reload = () => {
    setEditingRate(undefined);
    state.reload();
  };

  const showDailyRate = (value: string | null | undefined, row: CostGradeStandardItemOut) => {
    if (value != null && value !== '') return <span className="cost-number">{formatMoneyDisplay(value)}</span>;
    return row.rate_effective_month ? '无权限' : '待补价';
  };

  const showHourlyRate = (value: string | null | undefined, row: CostGradeStandardItemOut) => {
    if (value != null && value !== '') {
      return (
        <Tooltip title={`精确小时成本：${value} 元/小时`}>
          <span className="cost-number">{formatFixedTwoDecimals(value)}</span>
        </Tooltip>
      );
    }
    return row.rate_effective_month ? '无权限' : '待补价';
  };

  const columns: TableColumnsType<CostGradeStandardItemOut> = [
    {
      title: '成本级别',
      dataIndex: 'label',
      width: 116,
      fixed: 'left',
      render: (value: string) => <Typography.Text strong>{value}</Typography.Text>,
    },
    { title: '名称', dataIndex: 'display_name', width: 82, ellipsis: true },
    {
      title: '薪资下限',
      dataIndex: 'salary_lower',
      width: 72,
      align: 'right',
      render: (val: number | null | undefined, row) =>
        row.is_grade_band ? <span className="cost-number">{formatIntegerMoney(val)}</span> : '—',
    },
    {
      title: '薪资上限',
      dataIndex: 'salary_upper',
      width: 72,
      align: 'right',
      render: (val: number | null | undefined, row) =>
        row.is_grade_band ? <span className="cost-number">{formatIntegerMoney(val)}</span> : '—',
    },
    {
      title: '中位值',
      key: 'median',
      width: 98,
      align: 'right',
      render: (_, row) =>
        row.median_value != null && row.median_value !== '' ? (
          <span className="cost-number">
            {formatMoneyDisplay(row.median_value)} {MEDIAN_UNIT_LABELS[row.median_unit] ?? '元/月'}
          </span>
        ) : (
          '—'
        ),
    },
    {
      title: '日成本（元/人天）',
      dataIndex: 'daily_rate',
      width: 126,
      align: 'right',
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: showDailyRate,
    },
    {
      title: '小时成本（元/小时）',
      dataIndex: 'hourly_rate',
      width: 136,
      align: 'right',
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
      render: showHourlyRate,
    },
    {
      title: '级档定位',
      dataIndex: 'positioning',
      width: 168,
      ellipsis: { showTitle: true },
      render: (val: string) => val || '—',
    },
    {
      title: '版本来源',
      key: 'version_source',
      width: 126,
      render: (_, row) => (
        <Space orientation="vertical" size={2}>
          <Tag color={row.standard_effective_month === selectedMonth ? 'blue' : 'default'}>
            {row.standard_effective_month === selectedMonth
              ? '本月生效'
              : `沿用自 ${row.standard_effective_month}`}
          </Tag>
          {row.rate_effective_month && row.rate_effective_month !== row.standard_effective_month && (
            <Typography.Text type="secondary" style={{ fontSize: 11 }}>
              单价：{row.rate_effective_month}
            </Typography.Text>
          )}
        </Space>
      ),
    },
    {
      title: '操作',
      key: 'actions',
      width: 166,
      fixed: 'right',
      render: (_, row) => (
        <Space size={0} wrap={false}>
          <Button type="link" size="small" style={{ paddingInline: 2 }} onClick={() => setPersonaItem(row)}>
            查看画像
          </Button>
          {page?.can_edit_rates && (
            <Button type="link" size="small" style={{ paddingInline: 2 }} onClick={() => setEditingRate(row)}>
              改价
            </Button>
          )}
          {page?.can_edit_standards && (
            <Button
              type="link"
              size="small"
              style={{ paddingInline: 2 }}
              onClick={() => setStandardEditor({ open: true, label: row.label, mode: 'metadata' })}
            >
              编辑标准
            </Button>
          )}
        </Space>
      ),
    },
  ];

  return (
    <Space orientation="vertical" size={14} style={{ width: '100%' }}>
      {(allowMonthSelection || openHistory || page?.can_edit_standards || page?.can_publish_reevaluation) && (
        <FilterPanel>
          {allowMonthSelection && (
            <>
              <label htmlFor="grade-month">适用月份</label>
              <MonthInput
                id="grade-month"
                minDate={dayjs('2026-12-01')}
                allowClear={false}
                value={selectedMonth}
                onChange={value => {
                  if (value) {
                    setEditingRate(undefined);
                    setMonthValue(value);
                  }
                }}
              />
            </>
          )}
          {page?.can_edit_standards && (
            <Button
              type="primary"
              onClick={() => setStandardEditor({ open: true, label: 'L0', mode: 'bands' })}
            >
              维护区间与标准
            </Button>
          )}
          {page?.can_publish_reevaluation && (
            <Button
              onClick={() =>
                setReevalState({
                  open: true,
                  mode: 'CUTOVER_CALIBRATION',
                  targetMonth: selectedMonth <= '2026-12' ? '2027-01' : selectedMonth,
                  draftStandards: undefined,
                })
              }
            >
              上线存量校准试算
            </Button>
          )}
          {openHistory && <Button onClick={openHistory}>历史岗位标准</Button>}
        </FilterPanel>
      )}

      {page ? (
        <Table<CostGradeStandardItemOut>
          rowKey="label"
          bordered
          size="small"
          loading={state.loading}
          dataSource={page.items}
          columns={columns}
          pagination={false}
          scroll={{ x: 1198 }}
          locale={{ emptyText: '暂无标准' }}
          expandable={{
            columnWidth: 36,
            rowExpandable: row => Boolean(row.persona || row.positioning),
            expandedRowRender: row => (
              <div className="cost-grade-persona-expand">
                {row.positioning && (
                  <div style={{ marginBottom: 8 }}>
                    <Typography.Text strong>级档定位（能力标准）：</Typography.Text>
                    <span>{row.positioning}</span>
                  </div>
                )}
                <div>
                  <Typography.Text strong>人员画像：</Typography.Text>
                  <div className="cost-grade-persona-text">{row.persona || '暂无人员画像说明'}</div>
                </div>
              </div>
            ),
          }}
        />
      ) : (
        <ResourceState error={state.error} reload={reload} />
      )}

      {editingRate && page?.can_edit_rates && (
        <GradeRateEditor
          grade={editingRate}
          month={page.month}
          close={() => setEditingRate(undefined)}
          reload={reload}
          deny={error => {
            setEditingRate(undefined);
            state.deny(error);
          }}
        />
      )}

      <Drawer
        open={Boolean(personaItem)}
        title={personaItem ? `${personaItem.label} · ${personaItem.display_name}（${selectedMonth}）` : '人员画像详情'}
        size="default"
        styles={{ wrapper: { width: 640, maxWidth: '94vw' } }}
        onClose={() => setPersonaItem(undefined)}
        footer={
          <div style={{ textAlign: 'right' }}>
            <Button onClick={() => setPersonaItem(undefined)}>关闭</Button>
          </div>
        }
      >
        {personaItem && (
          <Space orientation="vertical" size={16} style={{ width: '100%' }}>
            <Descriptions bordered size="small" column={2}>
              <Descriptions.Item label="成本级别">{personaItem.label}</Descriptions.Item>
              <Descriptions.Item label="名称">{personaItem.display_name}</Descriptions.Item>
              <Descriptions.Item label="薪资区间">
                {personaItem.is_grade_band
                  ? `${formatIntegerMoney(personaItem.salary_lower)} ~ ${formatIntegerMoney(personaItem.salary_upper)} 元/月`
                  : '不按薪资区间（岗位/实习生固定档）'}
              </Descriptions.Item>
              <Descriptions.Item label="中位值">
                {personaItem.median_value
                  ? `${formatMoneyDisplay(personaItem.median_value)} ${MEDIAN_UNIT_LABELS[personaItem.median_unit] ?? '元/月'}`
                  : '—'}
              </Descriptions.Item>
              <Descriptions.Item label="标准版本月份">{personaItem.standard_effective_month}</Descriptions.Item>
              <Descriptions.Item label="日成本 / 小时成本">
                {personaItem.daily_rate
                  ? `${formatMoneyDisplay(personaItem.daily_rate)} 元/天 · ${formatFixedTwoDecimals(personaItem.hourly_rate)} 元/小时`
                  : '—'}
              </Descriptions.Item>
              <Descriptions.Item label="级档定位（能力标准）" span={2}>
                {personaItem.positioning || '—'}
              </Descriptions.Item>
            </Descriptions>
            <div>
              <Typography.Text strong style={{ display: 'block', marginBottom: 8 }}>
                人员画像（完整原文）
              </Typography.Text>
              <div className="cost-grade-persona-box">{personaItem.persona || '暂无人员画像说明'}</div>
            </div>
          </Space>
        )}
      </Drawer>

      {page && (
        <CostGradeStandardEditDrawer
          open={standardEditor.open}
          month={page.month}
          items={page.items}
          initialLabel={standardEditor.label}
          initialMode={standardEditor.mode}
          canPublishReevaluation={page.can_publish_reevaluation}
          onClose={() => setStandardEditor({ open: false, mode: 'metadata' })}
          onMetadataSaved={reload}
          onRequestBandReevaluation={draftStandards => {
            setStandardEditor({ open: false, mode: 'metadata' });
            setReevalState({
              open: true,
              mode: 'RULE_CHANGE',
              targetMonth: page.month,
              draftStandards,
            });
          }}
        />
      )}

      {page && (
        <CostGradeReevaluationModal
          open={reevalState.open}
          targetMonth={reevalState.targetMonth ?? page.month}
          mode={reevalState.mode}
          draftStandards={reevalState.draftStandards}
          canViewSalary={canViewSalary}
          canPublish={page.can_publish_reevaluation}
          onClose={() => setReevalState(prev => ({ ...prev, open: false }))}
          onPublished={() => reload()}
        />
      )}
    </Space>
  );
}
