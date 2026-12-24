import { useCallback, useState } from 'react';
import { MonthInput, ScrollableListPage } from '@mmos/ui';
import { Alert, Button, Collapse, Input, Modal, Pagination, Select, Space, Table, Tag, Tooltip, Typography } from 'antd';
import { ApiError, type Capabilities } from '../../projects/api';
import { ResourceState } from '../../projects/ResourceState';
import { useMutation, useResource } from '../../projects/useResource';
import { employmentTypeLabel } from '../../hr/employmentTypeLabels';
import { enumLabel } from '../../../shared/presentation/enumPresentation';
import { createUuid } from '../../../shared/api/idempotencyKey';
import { formatPayrollMoney } from '../presentation';
import { CoverageEditor, type EditTarget } from './CoverageEditor';
import { coverageApi, type CoverageKind, type PersonRow, type Proposal } from './coverageApi';

const words: Record<string, string> = {
  NONE: '未参保',
  ACTIVE: '在保',
  STOPPED: '已封存／退保',
  DEFERRED: '暂缓待补缴',
  SHOULD_BUY: '应购买',
  SHOULD_INSURE: '应投保',
  PENDING_BUY: '待投保',
  PENDING_INSURE: '待投保',
  PURCHASED: '已购买',
  INSURED: '已投保',
  PENDING_CANCEL: '待取消',
  CANCELLED: '已取消',
  PENDING_ADD: '待增员',
  PENDING_STOP: '待封存',
  PENDING_DEFER: '待暂缓',
  PENDING_BACKPAY: '待补缴',
  ADD: '增员',
  STOP: '减员',
  BACKPAY: '补缴',
  DEFER: '暂缓',
  PENDING: '待办理',
  SUBMITTED: '已提交',
  SUCCESS: '成功',
  FAILED: '失败',
  VOID: '原申请已作废',
  EARLY_MONTH: '月初轮',
  MID_MONTH: '15–20 日轮',
  MONTH: '月度',
  REVIEW: '待核对',
  CONFIRMED: '已确认',
  READY: '已归档',
  UNKNOWN: '送达情况待核实',
  SENT: '已送达',
  FUND_MISSING: '在保漏缴',
  FUND_OVERPAID: '封存／不在册多缴',
  FUND_NAME_MISMATCH: '姓名不符',
  FUND_DOCUMENT: '证件异常或记录重复',
  FUND_AMOUNT_VARIANCE: '个人或单位实缴波动',
  LIABILITY_UNINSURED: '应保未保',
  LIABILITY_NOT_CANCELLED: '应退未退',
  LIABILITY_BILL_UNCONFIRMED: '月度账单未确认',
  POLICY_UNCONFIRMED: '该月规则未核准',
  VARIANCE_RULE_UNCONFIRMED: '金额异常波动标准未配置',
  CUTOFF_UNCONFIRMED: '截止日或提醒规则未配置',
  LOCATION_CONFLICT: '岗位与工作地点信息待核实',
  INTERN_TYPE_UNVERIFIED: '实习类型待核实',
  CONTRACT_UNVERIFIED: '主合同未核实',
  MASTER_UNVERIFIED: '人员档案待核实',
  ENTITY_UNVERIFIED: '归属主体未核实',
  STATUS_UNVERIFIED: '在职状态待核实',
  ASSIGNMENT_CONFLICT: '任职或薪资档案存在冲突',
  HR_FACT_UNVERIFIED: '入职日期或员工编号待核实',
  EXIT_DATE_UNVERIFIED: '离职或变动日期待核实',
  HR_EFFECTIVE: '人员档案变动',
  ENTITY_TRANSFER: '主体变更',
  STOP_LEFT: '离职',
  STOP_FULL_TIME: '转全职',
  STOP_TRANSFER_ONLINE: '转线上',
  MANUAL: '人工登记',
  IMPORT: '账单导入',
  NORMAL: '正常缴存',
};
const noticeLabels: Record<string, string> = {
  PENDING: '待发送',
  SENDING: '发送中',
  BROKER_UNAVAILABLE: '通知服务暂不可用',
  CONFIG_UNAVAILABLE: '通知设置暂不可用',
  RECIPIENT_REVOKED: '收件权限已撤销',
  RETRY_EXHAUSTED: '已达到重试上限',
  RECIPIENT_UNBOUND: '收件人未绑定飞书',
  DELIVERY_UNCERTAIN: '请核实通知是否送达',
  FUND_TODO_ADD: '待增员',
  FUND_TODO_STOP: '待封存',
  FUND_TODO_DEFER: '待暂缓缴存',
  FUND_TODO_BACKPAY: '待补缴',
};
const label = (s: string) => words[s] ?? s;
const col = (title: string, dataIndex: string) => ({ title, dataIndex });
const coded = (title: string, dataIndex: string) => ({ ...col(title, dataIndex), render: (v: string) => label(v) });
const noticeColumn = (title: string, dataIndex: string) => ({
  ...col(title, dataIndex),
  render: (v: string) => noticeLabels[v] ?? label(v),
});
const personDisplay = (r: { person_name?: string; employee_no?: string; person_id?: number | null }) => {
  if (r.person_name && r.employee_no) return `${r.person_name} · ${r.employee_no}`;
  if (r.person_name) return r.person_name;
  if (r.employee_no) return r.employee_no;
  return '—';
};
const entityDisplay = (r: { entity_name?: string }) => r.entity_name || '—';

function beijingMonth() {
  return new Intl.DateTimeFormat('sv-SE', { year: 'numeric', month: '2-digit', timeZone: 'Asia/Shanghai' }).format(
    new Date(),
  );
}
const viewPerm = { FUND: 'payroll.view_housing_fund', LIABILITY: 'payroll.view_intern_liability' };
const managePerm = { FUND: 'payroll.manage_housing_fund', LIABILITY: 'payroll.manage_intern_liability' };

function CoverageSection({
  kind,
  capabilities,
  month,
  changeMonth,
  tabs,
  switchKind,
}: {
  kind: CoverageKind;
  capabilities: Capabilities;
  month: string;
  changeMonth: (s: string) => void;
  tabs: { key: string; label: string }[];
  switchKind: (k: string) => void;
}) {
  const [page, setPage] = useState(1);
  const [tab, setTab] = useState('tasks');
  const [edit, setEdit] = useState<EditTarget>();
  const [preview, setPreview] = useState<Proposal>();
  const [executionKey, setExecutionKey] = useState(createUuid);
  const [search, setSearch] = useState('');
  const [filterInput, setFilterInput] = useState('');
  const [stateFilter, setStateFilter] = useState<string>();

  const d = useResource(
    useCallback(
      (signal: AbortSignal) =>
        search
          ? coverageApi.desk(kind, month, (page - 1) * 50, signal, undefined, search)
          : coverageApi.desk(kind, month, (page - 1) * 50, signal, undefined),
      [kind, month, page, search],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const deny = (err: Error) => {
    if (err instanceof ApiError && [401, 403].includes(err.status)) {
      setEdit(undefined);
      setPreview(undefined);
      d.deny(err);
    }
  };
  const act = useMutation(deny);
  const data = d.data;
  const manage = capabilities.operations?.[managePerm[kind]] === true;
  const confirm = capabilities.operations?.['payroll.confirm_liability_bills'] === true;
  const exportable = capabilities.operations?.['payroll.export_sensitive_payroll'] === true;

  const ruleMissing = Boolean(data && !data.version);
  const exportDisabled = Boolean(data && (!data.version || !data.entities.length));
  const exportReason = ruleMissing
    ? '请先配置并确认本月办理规则后再导出'
    : data && !data.entities.length
      ? '当前暂无已启用的参保主体可导出'
      : undefined;

  function reload() {
    setPreview(undefined);
    setEdit(undefined);
    d.reload();
  }

  const personColumns = [
    col('工号', 'employee_no'),
    col('姓名', 'name'),
    col('参保公司', 'entity_name'),
    {
      title: '当前状态',
      dataIndex: 'state',
      render: (v: string, r: PersonRow) => label(kind === 'LIABILITY' && r.display_state ? r.display_state : v),
    },
    col('岗位', 'position'),
    col('地点', 'location'),
    col('生效日', 'effective_on'),
  ];
  const visibleProfiles = data
    ? kind === 'LIABILITY' && stateFilter
      ? data.profiles.filter(r => (r.display_state ?? r.state) === stateFilter)
      : data.profiles
    : [];

  return (
    <ScrollableListPage
      title="公积金与责任险"
      tabs={tabs}
      activeKey={kind}
      onTabChange={switchKind}
      actions={
        <Space wrap>
          <Button onClick={reload}>刷新</Button>
          {manage && <Button onClick={() => setEdit({ mode: 'config' })}>配置办理规则</Button>}
          {manage && (
            <Tooltip title={ruleMissing ? '请先点击「配置办理规则」确认本月参保主体与办理规则' : undefined}>
              <span style={{ display: 'inline-block' }}>
                <Button
                  loading={act.pending}
                  disabled={ruleMissing}
                  onClick={() =>
                    void act.run(
                      () => coverageApi.precheck(kind),
                      r => {
                        setExecutionKey(createUuid());
                        setPreview(r);
                      },
                    )
                  }
                >
                  核查今日增减员变动
                </Button>
              </span>
            </Tooltip>
          )}
          {exportable && (
            <Tooltip title={exportReason}>
              <span style={{ display: 'inline-block' }}>
                <Button disabled={exportDisabled} onClick={() => setEdit({ mode: 'export' })}>
                  导出增减员名单
                </Button>
              </span>
            </Tooltip>
          )}
          {kind === 'LIABILITY' && manage && (
            <Tooltip title={ruleMissing ? '请先配置本月办理规则后再登记账单' : undefined}>
              <span style={{ display: 'inline-block' }}>
                <Button type="primary" disabled={ruleMissing} onClick={() => setEdit({ mode: 'bill' })}>
                  登记/导入月度账单
                </Button>
              </span>
            </Tooltip>
          )}
        </Space>
      }
      filters={
        <Space wrap align="center">
          <Space size={6} align="center">
            <span>所属月份</span>
            <MonthInput
              aria-label="保障月份"
              allowClear={false}
              value={month}
              onChange={v => {
                if (v) changeMonth(v);
              }}
            />
          </Space>
          <Input.Search
            allowClear
            style={{ width: 220 }}
            placeholder="按姓名或员工编号筛选"
            value={filterInput}
            onChange={e => {
              const v = e.target.value;
              setFilterInput(v);
              if (!v) {
                setSearch('');
                setPage(1);
              }
            }}
            onSearch={s => {
              setSearch(s.trim());
              setPage(1);
            }}
          />
          <Select
            aria-label="台账视图"
            value={tab}
            style={{ width: 150 }}
            onChange={s => {
              setTab(s);
              setPage(1);
            }}
            options={[
              { value: 'tasks', label: '增减员待办' },
              { value: 'profiles', label: '参保档案' },
              { value: 'cost', label: kind === 'FUND' ? '实缴明细' : '缴费与退费' },
              { value: 'alerts', label: '异常预警与通知' },
            ]}
          />
          {kind === 'LIABILITY' && tab === 'profiles' && (
            <Select
              allowClear
              aria-label="责任险状态筛选"
              placeholder="按状态筛选"
              style={{ minWidth: 130 }}
              value={stateFilter}
              onChange={v => setStateFilter(v)}
              options={[
                { value: 'SHOULD_INSURE', label: '应投保' },
                { value: 'PENDING_INSURE', label: '待投保' },
                { value: 'INSURED', label: '已投保' },
                { value: 'PENDING_CANCEL', label: '待取消' },
                { value: 'CANCELLED', label: '已取消' },
              ]}
            />
          )}
        </Space>
      }
    >
      <div className="erp-scroll-list-scroll-body">
        {act.error && <Alert type="error" showIcon title={act.error.message} />}
        {!data ? (
          <ResourceState error={d.error} reload={reload} />
        ) : (
          <Space orientation="vertical" size={12} style={{ width: '100%' }}>
            {!data.version && (
              <Alert
                showIcon
                type="warning"
                title="本月公司主体或办理规则尚未确认，暂时只能查看历史记录。请先点击右上角「配置办理规则」。"
              />
            )}
            {tab === 'profiles' && (
              <Table<PersonRow>
                rowKey="id"
                pagination={false}
                dataSource={visibleProfiles}
                scroll={{ x: 960 }}
                columns={[
                  ...personColumns,
                  {
                    title: '更多资料',
                    render: (_, r) => (
                      <Collapse
                        ghost
                        size="small"
                        items={[
                          {
                            key: 'more',
                            label: '查看档案',
                            children: (
                              <Space orientation="vertical">
                                <span>
                                  工作号：{r.work_no || '—'}；证件尾号：{r.document_tail || '—'}
                                </span>
                                <span>
                                  合同归属：{r.company_name || '—'}；部门：{r.department || '—'}；用工／状态：
                                  {employmentTypeLabel(r.employment_type) || '—'} /{' '}
                                  {enumLabel('employment', r.employment_status)}
                                </span>
                                <span>
                                  添加时间：{r.created_at}；参保公司：{r.entity_enabled === false ? '已停用' : '启用'}
                                  ；当前办理：{r.workflow_state?.split('/').map(label).join(' / ') || '无待办'}
                                </span>
                                {r.note && <span>代缴说明：{r.note}</span>}
                                {kind === 'FUND' && (
                                  <span>
                                    城市：{r.city || '—'}；账号尾号：{r.account_tail || '—'}；基数：
                                    {r.base != null ? formatPayrollMoney(r.base) : '未核实'}；个人／单位比例：
                                    {r.personal_rate ?? '—'}% / {r.employer_rate ?? '—'}%；起缴／封存月：
                                    {r.start_month ?? '—'} / {r.stop_month ?? '—'}
                                  </span>
                                )}
                                {kind === 'LIABILITY' && (r.incidents?.length ?? 0) > 0 && (
                                  <span>
                                    出险记录：
                                    {r.incidents!
                                      .map(
                                        item =>
                                          `${item.note}${item.attachment_name ? `（附件：${item.attachment_name}）` : ''}`,
                                      )
                                      .join('；')}
                                  </span>
                                )}
                              </Space>
                            ),
                          },
                        ]}
                      />
                    ),
                  },
                  {
                    title: '操作',
                    render: (_, r) =>
                      manage ? (
                        <Space wrap>
                          {kind === 'FUND' && (
                            <Button size="small" onClick={() => setEdit({ mode: 'profile', row: r })}>
                              维护档案
                            </Button>
                          )}
                          {kind === 'LIABILITY' && (
                            <Button size="small" onClick={() => setEdit({ mode: 'incident', row: r })}>
                              出险备注
                            </Button>
                          )}
                          <Button size="small" onClick={() => setEdit({ mode: 'request', row: r })}>
                            手动发起增减员
                          </Button>
                        </Space>
                      ) : null,
                  },
                ]}
              />
            )}

            {tab === 'tasks' && (
              <Table
                rowKey="id"
                pagination={false}
                dataSource={data.tasks}
                scroll={{ x: 980 }}
                columns={[
                  { title: '员工', key: 'person', render: (_, r) => personDisplay(r) },
                  { title: '公司主体', key: 'entity', render: (_, r) => entityDisplay(r) },
                  coded('类别', 'action'),
                  coded('轮次', 'round'),
                  coded('办理状态', 'status'),
                  coded('来源', 'source'),
                  col('变动日期', 'event_on'),
                  {
                    title: '最近回执',
                    render: (_, r) =>
                      r.receipts.length ? (
                        <Tag>{label(r.receipts[r.receipts.length - 1].outcome || r.receipts[r.receipts.length - 1].archive)}</Tag>
                      ) : (
                        '—'
                      ),
                  },
                  {
                    title: '办理',
                    render: (_, r) =>
                      !manage ? null : ['PENDING', 'FAILED'].includes(r.status) ? (
                        <Button size="small" onClick={() => setEdit({ mode: 'submit', row: r })}>
                          {r.status === 'FAILED' ? '重新提交' : '标记已提交'}
                        </Button>
                      ) : r.status === 'SUBMITTED' ? (
                        <Space>
                          <Button size="small" onClick={() => setEdit({ mode: 'evidence', row: r })}>
                            上传回执
                          </Button>
                          <Button
                            size="small"
                            disabled={!r.receipts.some(e => e.archive === 'READY' && !e.outcome && e.version === r.version)}
                            onClick={() => setEdit({ mode: 'receipt', row: r })}
                          >
                            录入回执结果
                          </Button>
                        </Space>
                      ) : null,
                  },
                ]}
              />
            )}

            {tab === 'cost' &&
              (kind === 'FUND' ? (
                <Table
                  rowKey={r => `${r.source_id}:${r.person_id}:${r.type}`}
                  pagination={false}
                  dataSource={data.fund_ledger}
                  scroll={{ x: 820 }}
                  columns={[
                    { title: '员工', key: 'person', render: (_, r) => personDisplay(r) },
                    { title: '公司主体', key: 'entity', render: (_, r) => entityDisplay(r) },
                    coded('缴存类型', 'type'),
                    { title: '个人实缴', dataIndex: 'personal', align: 'right', render: (v: string) => formatPayrollMoney(v) },
                    { title: '单位成本', dataIndex: 'employer', align: 'right', render: (v: string) => formatPayrollMoney(v) },
                  ]}
                />
              ) : (
                <Table
                  rowKey="id"
                  dataSource={data.bills}
                  pagination={false}
                  scroll={{ x: 760 }}
                  expandable={{
                    expandedRowRender: b => (
                      <Table
                        rowKey="person_id"
                        size="small"
                        pagination={false}
                        dataSource={b.lines}
                        columns={[
                          { title: '员工', key: 'person', render: (_, r) => personDisplay(r) },
                          { title: '实际缴纳', dataIndex: 'premium', align: 'right', render: (v: string) => formatPayrollMoney(v) },
                          { title: '退费', dataIndex: 'refund', align: 'right', render: (v: string) => formatPayrollMoney(v) },
                        ]}
                      />
                    ),
                  }}
                  columns={[
                    { title: '公司主体', key: 'entity', render: (_, b) => entityDisplay(b) },
                    coded('来源', 'source'),
                    coded('状态', 'status'),
                    { title: '人数', key: 'count', render: (_, b) => `${b.lines.length} 人` },
                    {
                      title: '办理',
                      render: (_, b) =>
                        confirm &&
                        b.status === 'REVIEW' && (
                          <Button size="small" type="primary" onClick={() => setEdit({ mode: 'confirm', row: b })}>
                            确认月度账单
                          </Button>
                        ),
                    },
                  ]}
                />
              ))}

            {tab === 'alerts' && (
              <>
                <Table
                  rowKey={r => `${r.code}:${r.person_id}:${r.entity_id}:${r.source_id}`}
                  pagination={false}
                  dataSource={data.alerts}
                  scroll={{ x: 720 }}
                  columns={[
                    coded('异常原因', 'code'),
                    { title: '员工', key: 'person', render: (_, r) => personDisplay(r) },
                    { title: '公司主体', key: 'entity', render: (_, r) => entityDisplay(r) },
                  ]}
                />
                <Typography.Title level={5} style={{ margin: '12px 0 4px' }}>
                  通知发送记录
                </Typography.Title>
                <Table
                  rowKey="id"
                  dataSource={data.notices}
                  pagination={false}
                  scroll={{ x: 760 }}
                  columns={[
                    col('日期', 'day'),
                    noticeColumn('类别', 'code'),
                    col('项数', 'count'),
                    noticeColumn('状态', 'status'),
                    col('发送次数', 'attempts'),
                    noticeColumn('失败原因', 'error'),
                    {
                      title: '操作',
                      render: (_, n) =>
                        manage &&
                        ['FAILED', 'UNKNOWN', 'PENDING', 'SENDING'].includes(n.status) && (
                          <Button size="small" onClick={() => setEdit({ mode: 'retry', row: n })}>
                            核实并重发
                          </Button>
                        ),
                    },
                  ]}
                />
              </>
            )}

            <Pagination
              current={page}
              total={data.count}
              pageSize={50}
              hideOnSinglePage
              showSizeChanger={false}
              onChange={setPage}
            />
          </Space>
        )}
      </div>

      {edit && data && (
        <CoverageEditor
          target={edit}
          kind={kind}
          month={month}
          entities={data.entities}
          allEntities={data.all_entities}
          companies={data.companies}
          ruleConfig={data.rule_config}
          close={() => setEdit(undefined)}
          done={reload}
          denied={deny}
        />
      )}

      {preview && (
        <Modal
          open
          centered
          title="今日增减员变动核查"
          width={780}
          styles={{ body: { maxHeight: '66vh', overflowY: 'auto' } }}
          onCancel={() => setPreview(undefined)}
          okText="生成待办（不改动当前参保状态）"
          confirmLoading={act.pending}
          onOk={() =>
            void act.run(
              () => coverageApi.generate(executionKey, { kind, preview_digest: preview.digest }),
              reload,
            )
          }
        >
          <Typography.Paragraph>
            核查日期 {preview.day}。共发现 {preview.rows.length} 项变动，{preview.issues.length} 条异常待核实。
          </Typography.Paragraph>
          <Table
            size="small"
            rowKey={r => `${r.person_id}:${r.entity_id}:${r.action}`}
            dataSource={preview.rows}
            pagination={{ pageSize: 10, hideOnSinglePage: true, showSizeChanger: false }}
            columns={[
              {
                title: '员工',
                key: 'person',
                render: (_, r) =>
                  (r.person_id != null ? preview.person_labels?.[String(r.person_id)] : undefined) ||
                  personDisplay(r),
              },
              {
                title: '公司主体',
                key: 'entity',
                render: (_, r) =>
                  (r.entity_id != null ? preview.entity_labels?.[String(r.entity_id)] : undefined) ||
                  entityDisplay(r),
              },
              coded('类别', 'action'),
              col('批次月', 'batch_month'),
              coded('轮次', 'round'),
            ]}
          />
          {preview.issues.length > 0 && (
            <>
              <Typography.Title level={5} style={{ marginTop: 12 }}>
                待核实异常
              </Typography.Title>
              <Table
                size="small"
                rowKey={r => `${r.person_id}:${r.code}`}
                dataSource={preview.issues}
                pagination={{ pageSize: 10, hideOnSinglePage: true, showSizeChanger: false }}
                columns={[
                  {
                    title: '员工',
                    key: 'person',
                    render: (_, r) =>
                      (r.person_id != null ? preview.person_labels?.[String(r.person_id)] : undefined) ||
                      personDisplay(r),
                  },
                  coded('未生成原因', 'code'),
                ]}
              />
            </>
          )}
        </Modal>
      )}
    </ScrollableListPage>
  );
}

export default function PayrollCoveragePage({ capabilities }: { capabilities: Capabilities }) {
  const [selected, setSelected] = useState<CoverageKind>('FUND');
  const [month, setMonth] = useState(beijingMonth);
  const allowed = (['FUND', 'LIABILITY'] as const).filter(k => capabilities.operations?.[viewPerm[k]] === true);
  if (!allowed.length) return <Alert showIcon type="warning" title="暂无公积金或实习生责任险查看权限" />;
  const kind = allowed.includes(selected) ? selected : allowed[0];
  const permissionKey = [
    managePerm[kind],
    'payroll.confirm_liability_bills',
    'payroll.export_sensitive_payroll',
  ]
    .map(code => (capabilities.operations?.[code] === true ? '1' : '0'))
    .join('');
  return (
    <CoverageSection
      key={`${kind}:${month}:${permissionKey}`}
      kind={kind}
      month={month}
      changeMonth={setMonth}
      capabilities={capabilities}
      tabs={allowed.map(key => ({ key, label: key === 'FUND' ? '住房公积金' : '线下实习生责任险' }))}
      switchKind={k => setSelected(k as CoverageKind)}
    />
  );
}
