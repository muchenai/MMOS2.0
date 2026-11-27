import { Descriptions, Typography } from 'antd';
import type { Schema } from '../projects/api';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { OnboardingContractStatus, PersonnelStage } from './PersonnelStatus';

const personTypeLabels: Record<string, string> = {
  EMPLOYEE: '员工', INTERNAL: '内部人员', EXTERNAL: '外部人员',
};

export function PersonBasicPanel({ row }: { row: Schema['PersonDetail'] }) {
  const dossier = row.dossier;
  return <Descriptions column={{ xs: 1, sm: 2, lg: 3 }} layout="vertical" items={[
    ...(dossier?.values ? [
      { key: 'gender', label: '性别', children: dossier.values.gender ?? '暂无资料' },
      { key: 'phone', label: '联系电话', children: dossier.values.phone ?? '暂无资料' },
    ] : []),
    { key: 'hire', label: '入职日期', children: row.hire_date ?? '—' },
    { key: 'on-duty', label: '在岗时长', children: row.on_duty_days == null ? '待核实' : `${row.on_duty_days} 天` },
    { key: 'person-type', label: '人员类型', children: row.person_type ? personTypeLabels[row.person_type] ?? row.person_type : '待核对' },
    { key: 'type', label: '用工类型', children: row.employment_type || '—' },
    { key: 'level', label: '职级', children: row.job_level || '—' },
    { key: 'probation', label: '试用阶段', children: <EnumTag domain="probation" value={row.probation_status} /> },
    { key: 'stage', label: '人员阶段', children: <PersonnelStage value={row.personnel_stage} /> },
    { key: 'contract', label: '入职异常', children: <OnboardingContractStatus value={row.onboarding_contract_status} /> },
    { key: 'conversion', label: '转正日期', children: row.conversion_date ?? '—' },
    { key: 'status', label: '档案状态', children: <EnumTag domain="person" value={row.status} /> },
    { key: 'created', label: '建档时间', children: <Typography.Text type="secondary">{formatDateTime(row.created_at)}</Typography.Text> },
  ]} />;
}
