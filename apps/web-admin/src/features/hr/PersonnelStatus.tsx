import { Tag, Tooltip } from 'antd';
import type { Schema } from '../projects/api';
import { EnumTag } from '../../shared/presentation/EnumTag';

export function PersonnelStage({ value }: { value: Schema['PersonDetail']['personnel_stage'] }) {
  if (value === 'INTERNSHIP') return <Tag>实习期</Tag>;
  if (value === 'REEMPLOYED') return <Tag>劳务返聘</Tag>;
  if (value === 'PROBATION' || value === 'REGULAR') return <EnumTag domain="probation" value={value} />;
  return '待确认';
}

export function OnboardingContractStatus({ value }: { value: Schema['PersonDetail']['onboarding_contract_status'] }) {
  if (value === 'SIGNED') return '—';
  if (value === 'UNSIGNED') return <Tag color="warning">合同未签署</Tag>;
  return <Tooltip title="本次入职合同的签署结果尚未核实"><span>待核对</span></Tooltip>;
}
