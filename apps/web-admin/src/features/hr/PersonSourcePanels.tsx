import { useCallback } from 'react';
import { Alert, App, Button, Descriptions, Flex, Space, Table, Tag, Typography } from 'antd';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { hrApi, type LocalOnboardingRow } from './api';
import type { Schema } from '../projects/api';
import { PersonAttendanceRecords, type PersonAttendanceViewState } from './PersonAttendanceRecords';
import { PersonnelAttachmentLink } from './PersonnelAttachmentLink';
import { TrainingSubsidySummary } from './TrainingSubsidySummary';
import { isSourceAttachmentList, personnelSourceValue, readableSourceValue } from './personnelSourceValues';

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

function RecruitmentDetails({ row, reload, readOnly }: { row: LocalOnboardingRow; reload: () => void; readOnly: boolean }) {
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
      ...(row.project_training_schedule ? [
        { key: 'training-days', label: '本次培训工作日天数', children: String(row.project_training_schedule.locked_days) },
        { key: 'arrival-date', label: '培训开始日期', children: String(row.project_training_schedule.started_on) },
        { key: 'training-deadline', label: '评定截止日期', children: row.project_training_schedule.deadline_on ? `${String(row.project_training_schedule.deadline_on)} 18:00` : '公司日历待补齐' },
      ] : [
        { key: 'arrival-date', label: '首日培训日期', children: row.training_schedule?.day_one || row.arrival_date || '待核对' },
        { key: 'second-date', label: '次日培训日期', children: row.training_schedule?.day_two || '待核对' },
      ]),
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
      ? <TrainingSubsidySummary showAmounts={!readOnly} subsidy={row.training_subsidy} candidateId={readOnly ? undefined : row.candidate_id} reload={reload} />
      : <Typography.Text type="secondary">暂无本地培训补贴记录</Typography.Text>}
  </Space>;
}

export function PersonRecruitmentPanel({ personId, source, navigate, readOnly = false, canViewCandidates = false }: {
  personId: number;
  source?: Schema['PersonFeishuSource'] | null;
  navigate?: (path: string) => void;
  readOnly?: boolean;
  canViewCandidates?: boolean;
}) {
  const load = useCallback(
    (signal: AbortSignal) => hrApi.localOnboardingAccounts(signal, personId),
    [personId],
  );
  const state = useResource(load, { refreshOnPermissionsChanged: true });
  const references = [
    ['招聘入职编号', '招聘编号'], ['招聘联络人', '招聘联络人'], ['招聘计划', '招聘计划'],
    ['开始培训日期', '原培训开始日期'], ['培训开始年月', '培训开始年月'],
  ].flatMap(([key, label]) => {
    const value = personnelSourceValue(source, key);
    return value ? [{ key, label, children: value }] : [];
  });

  return <Flex vertical gap={12}>
    {references.length > 0 && <Descriptions size="small" title="飞书人员主库招聘资料"
      column={{ xs: 1, sm: 2 }} items={references} />}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<LocalOnboardingRow>
    size="small" rowKey="id" loading={state.loading} dataSource={state.data}
    scroll={{ x: 760 }} pagination={{ pageSize: 10, hideOnSinglePage: true }}
    expandable={{ expandedRowRender: row => <RecruitmentDetails row={row} reload={state.reload} readOnly={readOnly} /> }}
    locale={{ emptyText: '暂无已关联的招聘来源' }}
    columns={[
      { title: '招聘编号', dataIndex: 'recruitment_number', render: value => value || '待核对' },
      { title: '需求项目', dataIndex: 'project', render: value => value || '—' },
      { title: '招聘联络人', dataIndex: 'recruiter', render: value => value || '待核对' },
      { title: '培训通过日期', dataIndex: 'training_passed_date', render: value => value || '—' },
      ...(navigate ? [{
        title: '关联记录',
        render: (_: unknown, row: LocalOnboardingRow) => <Space><Button type="link" onClick={() => navigate(`/hr/onboarding/${row.id}`)}>查看入职办理</Button>{row.candidate_id && canViewCandidates && <Button type="link" onClick={() => navigate(`/hr/candidates/${row.candidate_id}`)}>查看候选记录</Button>}</Space>,
      }] : []),
    ]}
    />}
  </Flex>;
}

export function PersonAttendancePanel({
  personId,
  canReadApprovalRecords,
  navigate,
  attendanceState,
  onAttendanceChange,
}: {
  personId: number;
  canReadApprovalRecords: boolean;
  navigate: (path: string) => void;
  attendanceState?: Partial<PersonAttendanceViewState>;
  onAttendanceChange?: (next: PersonAttendanceViewState) => void;
}) {
  return (
    <PersonAttendanceRecords
      key={personId}
      personId={personId}
      canReadApprovalRecords={canReadApprovalRecords}
      navigate={navigate}
      persistedState={attendanceState}
      onPersistChange={onAttendanceChange}
    />
  );
}

const sourceStateLabels: Record<Schema['PersonFeishuSource']['state'], string> = {
  UNCONFIGURED: '未配置',
  NOT_READ: '尚未读取',
  AVAILABLE: '读取成功',
  STALE: '读取失败，保留上次成功数据',
  FAILED: '读取失败',
};

const personnelSourceNameLabels: Record<string, string> = {
  FEISHU_PERSONNEL_MASTER: '飞书人员主库多维表',
};

const personnelSourceFailureLabels: Record<string, string> = {
  personnel_record_ambiguous: '飞书人员主库存在多条相同工号记录，请人工核对',
  personnel_record_not_found: '飞书人员主库未找到对应工号记录',
  personnel_source_unavailable: '飞书人员主库暂时无法读取，请稍后重试',
  personnel_source_unconfigured: '尚未配置飞书人员主库来源映射',
  personnel_source_rejected: '飞书人员主库读取权限被拒绝，请检查应用授权',
  personnel_fields_not_verified: '飞书人员主库字段映射尚未完成核验',
  personnel_employee_no_missing: '员工缺少有效员工编号，暂无法匹配飞书主库',
};

function formatPersonnelSourceFailure(reason: string): string {
  const trimmed = reason.trim();
  if (personnelSourceFailureLabels[trimmed]) return personnelSourceFailureLabels[trimmed];
  if (trimmed.endsWith('_fields_not_verified')) return '飞书来源字段映射尚未完成核验，请先核对字段配置';
  if (/^[a-z0-9_.:-]+$/i.test(trimmed)) return '飞书人员主库读取异常，请稍后重试或联系管理员检查配置';
  return trimmed;
}

function renderSourceFieldValue(value: unknown) {
  if (isSourceAttachmentList(value)) {
    return <Space size={6} wrap>
      {value.map(file => <PersonnelAttachmentLink key={file.download_url} file={file} />)}
    </Space>;
  }
  return readableSourceValue(value) ?? '—';
}

export function PersonFeishuSourcePanel({
  personId,
  source,
  reload,
  deny,
}: {
  personId: number;
  source?: Schema['PersonFeishuSource'] | null;
  reload: () => void;
  deny: (error: Error) => void;
}) {
  const { message } = App.useApp();
  const refresh = useMutation(deny);
  const state = source?.state ?? 'NOT_READ';
  return <Flex vertical gap={16}>
    <Flex align="center" gap={8} wrap>
      <Tag color={state === 'AVAILABLE' ? 'green' : state === 'STALE' || state === 'FAILED' ? 'red' : undefined}>
        {sourceStateLabels[state]}
      </Tag>
      <Typography.Text type="secondary">
        已映射 {source?.mapped_field_count ?? 0} 项，最近成功读取 {formatDateTime(source?.last_success_at)}
      </Typography.Text>
      <Button loading={refresh.pending} onClick={() => void refresh.run(() => hrApi.refreshPersonFeishuSource(personId), () => { void message.success?.('飞书来源资料已刷新'); reload(); })}>刷新飞书来源</Button>
    </Flex>
    {refresh.error && <Alert type="error" showIcon title={refresh.error.message} />}
    {source?.failure_reason && <Alert type="warning" showIcon title="最近一次读取失败" description={formatPersonnelSourceFailure(source.failure_reason)} />}
    {source?.state && (source.source || source.last_attempt_at) && <Descriptions size="small" column={{ xs: 1, sm: 2 }} items={[
      { key: 'source', label: '来源', children: personnelSourceNameLabels[source.source] ?? source.source },
      { key: 'record', label: '记录关联', children: source.source_record_id ? '已匹配飞书主库记录' : '暂未匹配' },
      { key: 'attempt', label: '最近尝试时间', children: formatDateTime(source.last_attempt_at) },
    ]} />}
    <Table<Schema['PersonFeishuSource']['fields'][number]>
      size="small"
      rowKey="name"
      dataSource={source?.fields ?? []}
      pagination={{ pageSize: 20, showSizeChanger: false }}
      locale={{ emptyText: state === 'UNCONFIGURED' ? '尚未配置飞书人员主库' : '尚未同步到飞书档案资料' }}
      columns={[
        { title: '来源字段', dataIndex: 'name', width: 240 },
        { title: '来源值', dataIndex: 'value', render: (value: unknown, field) => field.redacted ? <Typography.Text type="secondary">无权限查看</Typography.Text> : renderSourceFieldValue(value) },
      ]}
    />
  </Flex>;
}
