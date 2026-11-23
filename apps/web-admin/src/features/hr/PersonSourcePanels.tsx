import { useCallback, useState } from 'react';
import { Alert, Button, DatePicker, Descriptions, Empty, Flex, Space, Table, Tabs, Typography } from 'antd';
import dayjs from 'dayjs';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { hrApi, type LocalOnboardingRow } from './api';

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
    scroll={{ x: 620 }} pagination={{ pageSize: 10, hideOnSinglePage: true }}
    expandable={{ expandedRowRender: row => <Descriptions size="small" column={{ xs: 1, sm: 2 }} items={[
      { key: 'recruiter', label: '招聘联络人', children: row.recruiter || '待核对' },
      { key: 'role', label: '应聘岗位', children: row.role || '待核对' },
      { key: 'work-location', label: '工作地点', children: row.work_location || '待核对' },
      { key: 'department', label: '部门', children: row.department || '待核对' },
      { key: 'arrival-date', label: '开始培训日期', children: row.arrival_date || '待核对' },
      { key: 'day1', label: '培训第1天', children: '按候选记录查看' },
      { key: 'day2', label: '日历第2培训日', children: '按候选记录查看' },
      { key: 'day1status', label: '第一天状态', children: row.hiring_intent || '待接入' },
      { key: 'result', label: '培训结果评定', children: row.training_passed_date ? '已通过' : '待评定' },
      { key: 'passed', label: '通过日期', children: row.training_passed_date || '—' },
      { key: 'assessed', label: '实际操作时间', children: '按候选记录查看' },
      { key: 'subsidy', label: '补贴信息', children: row.training_subsidy ? '按现有薪资权限查看' : '待接入' },
    ]} /> }}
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
      </Flex> },
      ...approvalTabs,
    ]} />
  </Flex>;
}
