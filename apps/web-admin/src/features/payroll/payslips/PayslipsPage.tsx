import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Descriptions, Drawer, Empty, Grid, Input, InputNumber, Segmented, Select, Space, Table, Tag, Typography } from 'antd';
import { MonthInput, PageState, ScrollableListPage } from '@mmos/ui';
import dayjs from 'dayjs';
import { employmentTypeLabel } from '../../hr/employmentTypeLabels';
import { AUTH_EXPIRED_EVENT } from '../../../shared/api/client';
import { formatDateTime } from '../../../shared/presentation/dateTime';
import { ApiError, type Capabilities } from '../../projects/api';
import { canOperate, PERMISSIONS_CHANGED_EVENT } from '../../projects/permissions';
import { ResourceState } from '../../projects/ResourceState';
import { PayExports } from './PayExports';
import { type OnPayrollDenied, usePayrollCommand, usePayrollRead } from '../monthlyTrialRequests';
import { payslipsApi as api, type Employee, type Entry, type Internal } from './api';

type Scope = { view: boolean; manage: boolean; summary: boolean; export: boolean; settle: boolean };
type Props = { month: string; scope: Scope; onDenied: OnPayrollDenied };
const stateLabel: Record<string, string> = {
  TRIAL: '试算预览',
  PENDING: '待生成',
  GENERATED: '待导出',
  EXPORTED: '已导出',
  DELIVERED: '已送达',
  DISPUTED: '员工有异议',
  QUEUED: '排队中',
  RUNNING: '生成中',
  READY: '可下载',
  FAILED: '生成失败',
  OPEN: '登记异议',
  RESOLVE: '处理异议',
};
const employment: Record<string, string> = {
  EMPLOYED: '在职',
  LEAVING: '离职中',
  LEFT: '已离职',
  PENDING_ONBOARDING: '待入职',
};

function Failure({ error }: { error?: Error }) {
  return error ? <Alert type="error" showIcon title={error.message} /> : null;
}

function SlipGroups({ groups }: { groups: Employee['groups'] }) {
  return groups.map(g => (
    <Descriptions
      key={g.title}
      bordered
      size="small"
      title={g.title}
      items={g.items.map(i => ({
        key: i.key,
        label: i.label,
        children: i.key === 'G' ? employmentTypeLabel(i.value) : i.value,
      }))}
    />
  ));
}

function Detail({
  entry,
  internal,
  current,
  canManage,
  onClose,
  reload,
  onDenied,
}: {
  entry: Entry;
  internal: boolean;
  current: boolean;
  canManage: boolean;
  onClose: () => void;
  reload: () => void;
  onDenied: OnPayrollDenied;
}) {
  const detail = usePayrollRead<Employee | Internal>(
    useCallback((signal: AbortSignal) => (internal ? api.reconcile(entry.id, signal) : api.preview(entry.id, signal)), [entry.id, internal]),
    onDenied,
  );
  const [note, setNote] = useState('');
  const write = usePayrollCommand(onDenied);
  const audit = detail.data && 'events' in detail.data ? detail.data : undefined;
  const event =
    audit?.state === 'EXPORTED'
      ? 'DELIVERED'
      : audit?.state === 'DELIVERED'
        ? 'OPEN'
        : audit?.state === 'DISPUTED'
          ? 'RESOLVE'
          : undefined;
  return (
    <Drawer open title={`${internal ? '内部核对' : '员工版预览'} · ${entry.name}（${entry.employee_no}）`} onClose={onClose} size="large">
      {!detail.data ? (
        <ResourceState error={detail.error} reload={detail.reload} />
      ) : (
        <Space orientation="vertical" style={{ width: '100%' }}>
          <Typography.Title level={4}>
            {detail.data.month} 工资条 · V{detail.data.version}
            {detail.data.version > 1 ? ' 更正版' : ''}
          </Typography.Title>
          {detail.data.reason && <Typography.Text>{detail.data.reason}</Typography.Text>}
          <SlipGroups groups={detail.data.groups} />
          {audit && (
            <>
              <Alert
                showIcon
                type="info"
                title={`补发应报税差额 ${audit.as_difference}（仅供财务和人事核对，员工工资条不展示）`}
                description={audit.internal_reason}
              />
              <Typography.Title level={5}>导出、送达与异议记录</Typography.Title>
              {audit.events.map((e, i) => (
                <div key={`${e.at}/${i}`}>
                  {formatDateTime(e.at)} · {stateLabel[e.action] ?? e.action} · {e.actor_name || '经办人'}
                  {e.note ? ` · ${e.note}` : ''}
                </div>
              ))}
              {!audit.events.length && <Typography.Text type="secondary">暂无办理记录</Typography.Text>}
              {canManage && current && event && entry.slip_id && (
                <>
                  <Input.TextArea
                    maxLength={500}
                    aria-label="线下办理备注"
                    placeholder={event === 'DELIVERED' ? '送达说明（选填）' : '请填写员工异议或处理结果'}
                    value={note}
                    onChange={e => setNote(e.target.value)}
                  />
                  <Button
                    disabled={event !== 'DELIVERED' && !note.trim()}
                    loading={write.pending}
                    onClick={() => {
                      const id = entry.slip_id;
                      if (id) {
                        void write.send(
                          `${id}:${event}:${note}`,
                          key => api.register(entry.id, { expected_slip_id: id, action: event, note: note.trim(), idempotency_key: key }),
                          () => {
                            setNote('');
                            detail.reload();
                            reload();
                          },
                        );
                      }
                    }}
                  >
                    {event === 'DELIVERED' ? '登记已送达' : event === 'OPEN' ? '登记线下异议' : '确认异议已处理'}
                  </Button>
                </>
              )}
            </>
          )}
          <Failure error={write.error} />
        </Space>
      )}
    </Drawer>
  );
}

function Entries({
  month,
  scope,
  closeId,
  trialReady,
  departments,
  refreshSeq,
  onDenied,
  openJobs,
}: Props & {
  trialReady: boolean;
  closeId: number | null;
  departments: string[];
  refreshSeq: number;
  openJobs: () => void;
}) {
  const [search, setSearch] = useState('');
  const [department, setDepartment] = useState<string>();
  const [employmentStatus, setEmploymentStatus] = useState<string>();
  const [mode, setMode] = useState<'latest' | 'history' | 'trial'>('latest');
  const [version, setVersion] = useState<number>(1);
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<{ entry: Entry; internal: boolean }>();
  const [format, setFormat] = useState<'PDF' | 'PNG'>('PDF');
  const [notice, setNotice] = useState('');
  const mounted = useRef(false);
  const screens = Grid.useBreakpoint();
  const trial = mode === 'trial';
  const latest = mode === 'latest';
  const historyVersion = mode === 'history' ? version : undefined;
  const ledger = usePayrollRead(
    useCallback(
      (signal: AbortSignal) =>
        api.entries(
          {
            month,
            search,
            department: department ?? '',
            employment_status: employmentStatus,
            version: historyVersion,
            trial,
            offset: (page - 1) * 30,
            limit: 30,
          },
          signal,
        ),
      [month, search, department, employmentStatus, historyVersion, trial, page],
    ),
    onDenied,
  );

  useEffect(() => {
    if (!mounted.current) {
      mounted.current = true;
      return;
    }
    setSelected(undefined);
    ledger.reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshSeq]);

  const write = usePayrollCommand(onDenied);
  const filtered = () => {
    setPage(1);
    setSelected(undefined);
    setNotice('');
    write.reset();
  };
  const retry = () => {
    if (!closeId || !latest) return;
    void write.send(
      `generation:${closeId}`,
      key => api.retryGeneration({ close_id: closeId, idempotency_key: key }),
      () => {
        setNotice('已提交重试');
        ledger.reload();
      },
    );
  };

  return (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      <Space wrap align="center" size={10}>
        <Segmented
          value={mode}
          disabled={write.pending}
          options={[
            { label: '最新正式版', value: 'latest' },
            { label: '历史版本', value: 'history' },
            { label: '试算预览', value: 'trial', disabled: !trialReady },
          ]}
          onChange={v => {
            if (v === 'latest' || v === 'trial' || v === 'history') {
              setMode(v);
              filtered();
            }
          }}
        />
        {mode === 'history' && (
          <InputNumber
            aria-label="工资条版本号"
            prefix="V"
            min={1}
            precision={0}
            value={version}
            onChange={v => {
              if (v) {
                setVersion(v);
                filtered();
              }
            }}
          />
        )}
        <Input.Search
          aria-label="姓名或员工编号"
          placeholder="姓名或员工编号"
          style={{ width: 200 }}
          allowClear
          onSearch={v => {
            setSearch(v.trim());
            filtered();
          }}
        />
        <Select
          aria-label="部门"
          placeholder="全部部门"
          style={{ width: 170 }}
          allowClear
          showSearch
          value={department}
          onChange={v => {
            setDepartment(v);
            filtered();
          }}
          options={departments.map(d => ({ value: d, label: d }))}
        />
        <Select
          aria-label="在职状态"
          placeholder="在职状态"
          style={{ width: 120 }}
          allowClear
          value={employmentStatus}
          onChange={v => {
            setEmploymentStatus(v);
            filtered();
          }}
          options={Object.entries(employment).map(([value, label]) => ({ value, label }))}
        />
        {scope.export && latest && (
          <Space size={6} align="center">
            <span>导出格式</span>
            <Select
              aria-label="工资条个人文件格式"
              style={{ width: 88 }}
              value={format}
              onChange={setFormat}
              options={[{ value: 'PDF', label: 'PDF' }, { value: 'PNG', label: 'PNG' }]}
            />
          </Space>
        )}
        {scope.manage && latest && !!closeId && ledger.data?.items.some(r => r.generation_error) && (
          <Button loading={write.pending} onClick={retry}>
            重试失败项
          </Button>
        )}
      </Space>
      {notice && <Alert type="success" showIcon title={notice} />}
      <Failure error={write.error} />
      {!ledger.data ? (
        <ResourceState error={ledger.error} reload={ledger.reload} />
      ) : (
        <Table<Entry>
          size="small"
          rowKey="id"
          dataSource={ledger.data.items}
          scroll={{ x: 1220 }}
          locale={{ emptyText: trial ? '暂无试算数据' : '暂无工资条' }}
          pagination={{
            current: page,
            pageSize: 30,
            total: ledger.data.count,
            showSizeChanger: false,
            onChange: p => {
              setPage(p);
              setSelected(undefined);
            },
          }}
          columns={[
            { title: '员工编号', dataIndex: 'employee_no', width: 160, onCell: () => ({ style: { whiteSpace: 'nowrap' } }) },
            { title: '姓名', dataIndex: 'name' },
            { title: '部门', dataIndex: 'department' },
            { title: '在职状态', render: (_, r) => employment[r.employment_status] ?? r.employment_status },
            { title: '工资条版本', render: (_, r) => (r.version ? `V${r.version}${r.version > 1 ? ' 更正版' : ''}` : '—') },
            {
              title: '状态',
              render: (_, r) => (
                <Space wrap>
                  {r.generation_error ? (
                    <Typography.Text type="danger">{r.generation_error}</Typography.Text>
                  ) : (
                    stateLabel[r.state] ?? r.state
                  )}
                  {latest && r.redelivery && <Tag color="orange">待补送</Tag>}
                </Space>
              ),
            },
            { title: '更正原因', render: (_, r) => r.correction_reason || '—' },
            {
              title: '操作',
              width: trial ? 116 : 264,
              fixed: screens.lg ? 'right' : undefined,
              render: (_, r) =>
                trial ? (
                  <Button size="small" onClick={() => setSelected({ entry: r, internal: false })}>
                    查看试算
                  </Button>
                ) : (
                  r.slip_id && (
                    <Space wrap>
                      <Button size="small" onClick={() => setSelected({ entry: r, internal: false })}>
                        员工版预览
                      </Button>
                      {(scope.manage || scope.summary || scope.settle) && (
                        <Button size="small" onClick={() => setSelected({ entry: r, internal: true })}>
                          {scope.manage && latest ? '内部核对/登记送达' : '核对记录'}
                        </Button>
                      )}
                      {scope.export && !!closeId && latest && (
                        <Button
                          size="small"
                          disabled={write.pending}
                          onClick={() =>
                            void write.send(
                              `single:${closeId}:${r.slip_id}:${format}`,
                              key =>
                                api.export({
                                  close_id: closeId,
                                  person_id: r.person_id,
                                  department: '',
                                  kind: 'SINGLE',
                                  file_format: format,
                                  idempotency_key: key,
                                }),
                              openJobs,
                            )
                          }
                        >
                          导出单人 {format}
                        </Button>
                      )}
                    </Space>
                  )
                ),
            },
          ]}
        />
      )}
      {selected &&
        (trial ? (
          <Drawer open title={`试算预览 · ${selected.entry.name}（${selected.entry.employee_no}）`} onClose={() => setSelected(undefined)} size="large">
            <Space orientation="vertical" style={{ width: '100%' }}>
              {selected.entry.trial_groups?.length ? (
                <SlipGroups groups={selected.entry.trial_groups} />
              ) : (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无试算明细" />
              )}
            </Space>
          </Drawer>
        ) : (
          <Detail
            key={`${selected.entry.id}:${selected.internal}`}
            {...selected}
            current={latest && !!closeId}
            canManage={scope.manage}
            onClose={() => setSelected(undefined)}
            onDenied={onDenied}
            reload={ledger.reload}
          />
        ))}
    </Space>
  );
}

function Summary({ month, refreshSeq, onDenied }: Pick<Props, 'month' | 'onDenied'> & { refreshSeq: number }) {
  const data = usePayrollRead(useCallback((signal: AbortSignal) => api.summary(month, signal), [month]), onDenied);
  const mounted = useRef(false);
  useEffect(() => {
    if (!mounted.current) {
      mounted.current = true;
      return;
    }
    data.reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshSeq]);

  if (!data.data) return <ResourceState error={data.error} reload={data.reload} />;
  const s = data.data;
  return (
    <Descriptions
      title={`${s.month} 全月薪资汇总（V${s.version}）`}
      bordered
      items={[
        { key: 'people', label: '人数', children: s.people },
        { key: 'taxable', label: '报税工资合计', children: s.AU },
        { key: 'taxable_arrears', label: '补发应报税差额合计', children: (s as { AS?: string }).AS ?? '0.00' },
        { key: 'deductions', label: '代扣合计', children: s.BA },
        { key: 'net', label: '实发工资合计', children: s.BB },
        ...Object.entries(s.states).map(([k, v]) => ({ key: k, label: stateLabel[k] ?? k, children: `${v} 人` })),
      ]}
    />
  );
}

function SlipWorkspace({
  month,
  scope,
  onDenied,
  tab,
  refreshSeq,
  onStatusLabel,
  openJobs,
}: Props & {
  tab: string;
  refreshSeq: number;
  onStatusLabel: (tag: string) => void;
  openJobs: () => void;
}) {
  const period = usePayrollRead(useCallback((signal: AbortSignal) => api.period(month, signal), [month]), onDenied);
  const mounted = useRef(false);
  useEffect(() => {
    if (!mounted.current) {
      mounted.current = true;
      return;
    }
    period.reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshSeq]);

  const closeId = period.data?.close_id ?? null;
  const tag = period.data
    ? closeId
      ? `已归档 V${period.data.version}`
      : period.data.ready
        ? '试算已核对'
        : '待算薪核对'
    : '';

  useEffect(() => {
    onStatusLabel(tag);
  }, [tag, onStatusLabel]);

  if (!period.data) return <ResourceState error={period.error} reload={period.reload} />;
  const departments = period.data.departments ?? [];

  return (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      {tab === 'entries' && (
        <Entries
          month={month}
          scope={scope}
          closeId={closeId}
          trialReady={!closeId && !!period.data.ready}
          departments={departments}
          refreshSeq={refreshSeq}
          onDenied={onDenied}
          openJobs={openJobs}
        />
      )}
      {tab === 'summary' &&
        (closeId || period.data.ready ? (
          <Summary month={month} refreshSeq={refreshSeq} onDenied={onDenied} />
        ) : (
          <div style={{ padding: '56px 0' }}>
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description="本月尚未完成算薪核对，完成月薪核对后可查看全月汇总"
            />
          </div>
        ))}
      {tab === 'jobs' && (
        <PayExports
          month={month}
          onDenied={onDenied}
          closeId={closeId}
          departments={departments}
          refreshSeq={refreshSeq}
          bank={false}
        />
      )}
    </Space>
  );
}

function Workspace({ month, scope, onMonth, onDenied }: Props & { onMonth: (v: string) => void }) {
  const tabs = [
    ...(scope.view || scope.manage ? [{ key: 'entries', label: '员工工资条' }] : []),
    ...(scope.summary ? [{ key: 'summary', label: '全月汇总' }] : []),
    ...(scope.export ? [{ key: 'jobs', label: '工资条导出' }] : []),
    ...(scope.settle ? [{ key: 'settlements', label: '发薪表' }] : []),
  ];
  const [tab, setTab] = useState(tabs[0].key);
  const [refreshSeq, setRefreshSeq] = useState(0);
  const [statusLabel, setStatusLabel] = useState('');

  return (
    <ScrollableListPage
      title="每月工资条"
      tabs={tabs}
      activeKey={tab}
      onTabChange={setTab}
      actions={<Button onClick={() => setRefreshSeq(n => n + 1)}>刷新</Button>}
      filters={
        <Space wrap align="center" size={12}>
          <Space size={6} align="center">
            <span>工资归属月</span>
            <MonthInput
              aria-label="工资归属月"
              value={month}
              allowClear={false}
              onChange={d => d && onMonth(d)}
            />
          </Space>
          {tab !== 'settlements' && statusLabel && <Tag color={statusLabel.startsWith('已归档') ? 'green' : statusLabel === '试算已核对' ? 'blue' : 'default'}>{statusLabel}</Tag>}
        </Space>
      }
    >
      <div className="erp-scroll-list-scroll-body">
        {tab === 'settlements' ? (
          <PayExports key={month} month={month} refreshSeq={refreshSeq} onDenied={onDenied} bank />
        ) : (
          <SlipWorkspace
            key={month}
            tab={tab}
            refreshSeq={refreshSeq}
            onStatusLabel={setStatusLabel}
            openJobs={() => setTab('jobs')}
            month={month}
            scope={scope}
            onDenied={onDenied}
          />
        )}
      </div>
    </ScrollableListPage>
  );
}

export default function PayslipsPage({ capabilities }: { capabilities: Capabilities }) {
  const [month, setMonth] = useState(() => dayjs().subtract(1, 'month').format('YYYY-MM'));
  const [denied, setDenied] = useState<Error>();
  const [rev, setRev] = useState(0);
  useEffect(() => {
    const refresh = () => setRev(n => n + 1);
    const expire = () => setDenied(new ApiError(401, undefined));
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, refresh);
    window.addEventListener(AUTH_EXPIRED_EVENT, expire);
    return () => {
      window.removeEventListener(PERMISSIONS_CHANGED_EVENT, refresh);
      window.removeEventListener(AUTH_EXPIRED_EVENT, expire);
    };
  }, []);
  const has = (p: string) => canOperate(capabilities, `payroll.${p}`);
  const scope = {
    view: has('view_payslips'),
    manage: has('manage_payslips'),
    summary: has('view_payslip_summary'),
    export: has('export_payslips'),
    settle: has('export_salary_bank'),
  };
  if (!Object.values(scope).some(Boolean)) return <PageState state="forbidden" />;
  if (denied) return <ResourceState error={denied} reload={() => setDenied(undefined)} />;
  return (
    <Workspace
      key={`${Object.values(scope).join(':')}:${rev}`}
      month={month}
      onMonth={setMonth}
      scope={scope}
      onDenied={setDenied}
    />
  );
}
