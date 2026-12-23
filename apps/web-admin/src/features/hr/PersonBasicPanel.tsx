import { Descriptions, Tag, Typography } from 'antd';
import type { ReactNode } from 'react';
import type { Schema } from '../projects/api';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { OnboardingContractStatus, PersonnelStage } from './PersonnelStatus';
import { employmentTypeLabel } from './employmentTypeLabels';
import { formatOnDutyDays } from './onDutyDays';
import { personnelSourceValue } from './personnelSourceValues';

const personTypeLabels: Record<string, string> = {
  EMPLOYEE: '员工', INTERNAL: '内部人员', EXTERNAL: '外部人员',
};

export function PersonBasicPanel({ row, monthlyCostLabel }: { row: Schema['PersonDetail']; monthlyCostLabel?: ReactNode }) {
  const dossier = row.dossier;
  const source = row.feishu_source;
  const companyAccountValues = [...new Set(['工作号', '飞书账号'].map(name => personnelSourceValue(source, name)).filter(Boolean))];
  return <Descriptions className="person-detail__basic" column={{ xs: 1, sm: 2, lg: 3 }} layout="horizontal" items={[
    { key: 'gender', label: '性别', children: dossier?.values?.gender ?? personnelSourceValue(source, '性别') ?? '暂无资料' },
    { key: 'phone', label: '联系电话', children: dossier?.values?.phone ?? personnelSourceValue(source, '联系电话') ?? '暂无资料' },
    { key: 'email', label: '邮箱', children: personnelSourceValue(source, '邮箱') ?? '暂无资料' },
    { key: 'company-account', label: '企业飞书账号', children: companyAccountValues.length > 1
      ? <>{companyAccountValues.join(' / ')} <Tag color="orange">来源待核对</Tag></>
      : companyAccountValues[0] ?? '暂无资料' },
    { key: 'personal-account', label: '个人飞书账号', children: personnelSourceValue(source, '个人飞书帐号') ?? '暂无资料' },
    { key: 'hire', label: '入职日期', children: row.hire_date ?? row.probation_start_date ?? '—' },
    { key: 'probation-start', label: '试用期开始日期', children: row.probation_start_date ?? '待核对' },
    { key: 'first-work', label: '首次参加工作日期', children: row.first_work_date ?? '待核对' },
    { key: 'special-plans', label: '特殊计划', children: row.special_plans?.length ? row.special_plans.map(plan => <Tag key={plan}>{plan}</Tag>) : '暂无已确认计划' },
    { key: 'on-duty', label: '在岗时长', children: formatOnDutyDays(row.on_duty_days, row.employment_status, row.hire_date ?? row.probation_start_date) },
    { key: 'person-type', label: '人员类型', children: row.person_type ? personTypeLabels[row.person_type] ?? row.person_type : '待核对' },
    { key: 'type', label: '用工类型', children: employmentTypeLabel(row.employment_type) || '—' },
    { key: 'level', label: '职级', children: row.job_level || '—' },
    ...(monthlyCostLabel ? [{ key: 'cost-label', label: '人员成本级别', children: monthlyCostLabel }] : []),
    { key: 'probation', label: '试用阶段', children: <EnumTag domain="probation" value={row.probation_status} /> },
    { key: 'stage', label: '人员阶段', children: <PersonnelStage value={row.personnel_stage} /> },
    { key: 'contract', label: '入职合同状态', children: <OnboardingContractStatus value={row.onboarding_contract_status} /> },
    { key: 'conversion', label: '转正日期', children: row.conversion_date ?? '—' },
    { key: 'status', label: '档案状态', children: <EnumTag domain="person" value={row.status} /> },
    { key: 'created', label: '建档时间', children: <Typography.Text type="secondary">{formatDateTime(row.created_at)}</Typography.Text> },
    { key: 'work-experience', label: '工作经历', span: 'filled', children: row.workExperienceSummary ?? '暂无工作经历' },
  ]} />;
}
