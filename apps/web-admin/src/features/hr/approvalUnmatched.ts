import type { Schema } from '../projects/api';

type UnmatchedSubjectFields = {
  subject_ref_name?: string | null;
  subject_ref_employee_no?: string | null;
  unmatched_reason_code?: string | null;
  unmatched_reason?: string | null;
};

type ApprovalSubjectFields = UnmatchedSubjectFields &
  Pick<Schema['ApprovalDisplayEntry'], 'metadata_status' | 'employee_no' | 'person_name'>;

export const UNMATCHED_REASON_LABELS: Record<string, string> = {
  subject_missing: '审批表单未填写申请人/人员控件，暂无法匹配人员主库',
  subject_ambiguous: '审批表单选择了多名人员，系统无法自动确定归属',
  feishu_mapping_missing: '未同步到该员工的飞书账号映射，请在飞书同步中心同步通讯录并完成身份关联',
  person_not_internal: '该飞书账号映射到的员工属于外部人员库，不属于内部员工主库',
  company_mismatch: '该员工主库「所属公司」为空或与当前审批配置主体不一致，请在人员主库核对所属公司',
  employee_no_mismatch: '该员工的飞书映射工号与人员主库当前工号不一致，请核对工号并重新同步映射',
};

export function unmatchedReasonText(row: UnmatchedSubjectFields): string | undefined {
  if (row.unmatched_reason) return row.unmatched_reason;
  if (row.unmatched_reason_code) return UNMATCHED_REASON_LABELS[row.unmatched_reason_code];
  return undefined;
}

export function formatUnmatchedSubjectRef(row: UnmatchedSubjectFields): string {
  const name = row.subject_ref_name?.trim();
  const empNo = row.subject_ref_employee_no?.trim();
  if (name && empNo) return `未匹配（飞书原单：${name} / 工号：${empNo}）`;
  if (name) return `未匹配（飞书原单：${name}）`;
  if (empNo) return `未匹配（飞书工号：${empNo}）`;
  return '未匹配';
}

export function formatUnmatchedEmployeeNo(row: UnmatchedSubjectFields): string {
  const empNo = row.subject_ref_employee_no?.trim();
  return empNo ? `未匹配（飞书原单：${empNo}）` : '未匹配';
}

export function formatApprovalEmployeeNo(row: ApprovalSubjectFields): string {
  if (row.employee_no) return row.employee_no;
  if (row.metadata_status === 'FAILED') return '读取失败';
  if (row.metadata_status === 'NOT_READ') return '待读取';
  return formatUnmatchedEmployeeNo(row);
}

export function formatApprovalPersonName(row: ApprovalSubjectFields): string {
  if (row.person_name) return row.person_name;
  if (row.metadata_status === 'FAILED') return '读取失败';
  if (row.metadata_status === 'NOT_READ') return '待读取';
  return formatUnmatchedSubjectRef(row);
}
