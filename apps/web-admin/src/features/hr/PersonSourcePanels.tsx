import { useCallback, useState } from 'react';
import { Alert, Button, DatePicker, Descriptions, Empty, Flex, Space, Table, Tabs, Typography } from 'antd';
import dayjs from 'dayjs';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { hrApi, type LocalOnboardingRow } from './api';
import { TrainingSubsidySummary } from './TrainingSubsidySummary';

const hiringIntentLabels: Record<NonNullable<LocalOnboardingRow['hiring_intent']>, string> = {
  PENDING: '待确认',
  CONFIRMED: '已确认入职',
  DECLINED: '已拒绝入职',
};

const accountStatusLabels: Record<LocalOnboardingRow['account']['status'], string> = {
  pending: '待开通',
  created: '已创建，待激活',
  activated: '已激活',
};

const contractStatusLabels: Record<LocalOnboardingRow['contract_status'], string> = {
  unknown: '暂无签署记录',
  unsigned: '签署中',
  signed: '已签署',
};

const materialStatusLabels: Record<NonNullable<LocalOnboardingRow['material_check']>['state'], string> = {
  UNLINKED: '未关联',
  REVIEW: '待核对',
  SUBMITTED: '已提交，待核验',
  INCOMPLETE: '资料不完整',
  COMPLETE: '资料完整',
};

const registrationStateLabels: Record<NonNullable<LocalOnboardingRow['formal_registration']>['state'], string> = {
  registered: '已建档',
  waiting: '等待建档条件',
  ready: '可以建档',
  failed: '建档失败，待处理',
};

const trainingScheduleIssueLabels: Record<NonNullable<LocalOnboardingRow['training_schedule']>['issue'] & string, string> = {
  arrival_date_missing: '缺少首日培训日期',
  calendar_company_unknown: '公司日历归属待核对',
  calendar_incomplete: '公司日历存在缺项',
  next_workday_missing: '未找到次日培训日期',
};

function RecruitmentDetails({ row, reload }: { row: LocalOnboardingRow; reload: () => void }) {
  const materialState = row.material_check?.state;
  const registrationState = row.formal_registration?.state;
  return <Space orientation="vertical" size="middle" style={{ width: '100%' }}>
    <Descriptions size="small" column={{ xs: 1, sm: 2 }} items={[
      { key: 'recruitment-number', label: '招聘编号', children: row.recruitment_number || '待核对' },
      { key: 'recruitment-link', label: '招聘编号状态', children: row.recruitment_link_verified ? '已核验' : '待核验' },
      { key: 'recruiter', label: '招聘联络人', children: row.recruiter || '待核对' },
      { key: 'role', label: '应聘岗位', children: row.role || '待核对' },
      { key: 'work-location', label: '工作地点', children: row.work_location || '待核对' },
      { key: 'department', label: '部门', children: row.department || '待核对' },
      { key: 'arrival-date', label: '首日培训日期', children: row.training_schedule?.day_one || row.arrival_date || '待核对' },
      { key: 'second-date', label: '次日培训日期', children: row.training_schedule?.day_two || '待核对' },
      ...(row.training_schedule?.issue ? [{ key: 'schedule-issue', label: '培训日程状态', children: trainingScheduleIssueLabels[row.training_schedule.issue] }] : []),
      { key: 'hiring-intent', label: '入职意愿', children: row.hiring_intent ? hiringIntentLabels[row.hiring_intent] : '待确认' },
      { key: 'hiring-confirmed', label: '入职确认', children: row.hiring_confirmed ? '已确认' : '待确认' },
      { key: 'passed', label: '培训通过日期', children: row.training_passed_date || '待评定' },
      { key: 'account', label: '企业账号', children: accountStatusLabels[row.account.status] },
      { key: 'contract', label: '合同状态', children: contractStatusLabels[row.contract_status] },
      { key: 'material', label: '本人资料', children: materialState ? materialStatusLabels[materialState] : '尚未提交' },
      { key: 'registration', label: '人员建档', children: registrationState ? registrationStateLabels[registrationState] : '待核对' },
    ]} />
    {row.training_subsidy
      ? <TrainingSubsidySummary subsidy={row.training_subsidy} candidateId={row.candidate_id} reload={reload} />
      : <Typography.Text type="secondary">暂无本地培训补贴记录</Typography.Text>}
  </Space>;
}

export function PersonRecruitmentPanel({ personId, navigate }: {
  personId: number;
  navigate: (path: string) => void;
}) {
  const load = useCallback(
    (signal: AbortSignal) => hrApi.localOnboardingAccounts(signal, personId),
    [personId],
  );
  const state = useResource(load, { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;

  return <Table<LocalOnboardingRow>
    size="small" rowKey="id" loading={state.loading} dataSource={state.data}
    scroll={{ x: 760 }} pagination={{ pageSize: 10, hideOnSinglePage: true }}
    expandable={{ expandedRowRender: row => <RecruitmentDetails row={row} reload={state.reload} /> }}
    locale={{ emptyText: '暂无已关联的招聘来源' }}
    columns={[
      { title: '招聘编号', dataIndex: 'recruitment_number', render: value => value || '待核对' },
      { title: '需求项目', dataIndex: 'project', render: value => value || '—' },
      { title: '招聘联络人', dataIndex: 'recruiter', render: value => value || '待核对' },
      { title: '培训通过日期', dataIndex: 'training_passed_date', render: value => value || '—' },
      {
        title: '关联记录',
        render: (_, row) => <Space><Button type="link" onClick={() => navigate(`/hr/onboarding/${row.id}`)}>查看入职办理</Button>{row.candidate_id && <Button type="link" onClick={() => navigate(`/hr/candidates/${row.candidate_id}`)}>查看候选记录</Button>}</Space>,
      },
    ]}
  />;
}

export function PersonAttendancePanel({ personId, canReadApprovalRecords }: {
  personId: number;
  canReadApprovalRecords: boolean;
}) {
  const [month, setMonth] = useState(() => dayjs(new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  }).format(new Date())).startOf('month'));
  const monthInputId = `person-${personId}-attendance-month`;
  const monthText = month.format('YYYY-MM');
  const currentMonthText = new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit',
  }).format(new Date());
  const isCurrentMonth = monthText === currentMonthText;
  const state = useResource(useCallback((signal: AbortSignal) => hrApi.personAttendance(personId, monthText, signal), [personId, monthText]), { refreshOnPermissionsChanged: true });
  const approvalTabs = [
    { key: 'leave', label: '请假记录' },
    { key: 'overtime', label: '加班记录' },
  ].map(tab => ({
    ...tab,
    children: canReadApprovalRecords
      ? <Alert type="info" showIcon title={`${tab.label}待接入`} />
      : <Alert type="warning" showIcon title="当前账号没有人事审批读取权限" />,
  }));

  return <Flex vertical gap={16}>
    <Flex align="center" gap={8} wrap>
      <label htmlFor={monthInputId}>统计月份</label>
      <DatePicker id={monthInputId} picker="month" value={month} format="YYYY-MM" allowClear={false}
        onChange={value => { if (value) setMonth(value); }} />
      <Button loading={state.loading} onClick={state.reload}>{isCurrentMonth ? '刷新本月出勤' : '重读所选月份出勤'}</Button>
    </Flex>
    <Tabs destroyOnHidden items={[
      { key: 'daily', label: '每日出勤', children: <Flex vertical gap={16}>
        <Descriptions bordered size="small" column={{ xs: 1, sm: 2 }} items={[
          { key: 'days', label: '月度出勤天数', children: state.data?.state === 'AVAILABLE' ? state.data.total_days ?? '已读取但未汇总' : state.data?.state === 'NOT_CONNECTED' ? '待接入' : '未取得数据' },
          { key: 'hours', label: '月度总工时', children: state.data?.state === 'AVAILABLE' ? state.data.total_hours ?? '已读取但未汇总' : state.data?.state === 'NOT_CONNECTED' ? '待接入' : '未取得工时' },
          { key: 'source', label: '资料来源', children: state.data?.source ?? (state.data?.state === 'NOT_CONNECTED' ? '待接入' : '待核对') },
          { key: 'read-at', label: '最近读取时间', children: formatDateTime(state.data?.read_at) },
        ]} />
        <section aria-label="每日出勤明细">
          <Typography.Title level={5}>每日出勤明细</Typography.Title>
          {state.data?.state === 'AVAILABLE' && state.data.daily.length > 0
            ? <Table size="small" rowKey="date" dataSource={state.data.daily} pagination={false} columns={[{ title: '日期', dataIndex: 'date' }, { title: '状态', dataIndex: 'status', render: value => value ?? '—' }, { title: '明细', dataIndex: 'values', render: value => JSON.stringify(value) }]} />
            : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={`${month.format('YYYY-MM')} 的飞书出勤明细${state.data?.state === 'NOT_CONNECTED' ? '尚未接入' : '暂无记录'}`} />}
        </section>
        <section aria-label="出勤异常记录">
          <Typography.Title level={5}>异常记录</Typography.Title>
          <Typography.Text type="secondary">异常记录来源待核实</Typography.Text>
        </section>
        <section aria-label="出勤读取历史">
          <Typography.Title level={5}>读取历史</Typography.Title>
          {state.data?.history?.length
            ? <Table size="small" rowKey="read_at" dataSource={state.data.history} pagination={false}
              columns={[{ title: '读取时间', dataIndex: 'read_at', render: formatDateTime }, { title: '总工时', dataIndex: 'total_hours', render: value => value ?? '未取得' }, { title: '出勤天数', dataIndex: 'total_days', render: value => value ?? '未汇总' }, { title: '来源', dataIndex: 'source' }]} />
            : <Typography.Text type="secondary">暂无读取历史</Typography.Text>}
        </section>
      </Flex> },
      ...approvalTabs,
    ]} />
  </Flex>;
}
