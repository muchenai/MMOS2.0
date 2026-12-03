import { Alert, Descriptions, Tag } from 'antd';
import type { Schema } from '../projects/api';

const assignmentStatusLabels: Record<Schema['PersonDetail']['assignment_status'], string> = {
  VALID: '已核验',
  PERSON_INELIGIBLE: '人员状态待核对',
  COMPANY_UNCONFIRMED: '公司待核对',
  NO_CURRENT_ASSIGNMENT: '暂无当前任职',
  ASSIGNMENT_CONFLICT: '任职关系冲突',
  PROJECTION_CONFLICT: '任职信息冲突',
  STRUCTURE_INVALID: '组织结构待核对',
  READ_CHANGED: '读取期间发生变化',
};

function assignmentStatusTag(status?: Schema['PersonDetail']['assignment_status']) {
  const label = status ? assignmentStatusLabels[status] : '待核对';
  return <Tag color={status === 'VALID' ? 'green' : undefined}>{label}</Tag>;
}

export function PersonAssignmentSummary({ row }: { row: Schema['PersonDetail'] }) {
  return <>
    <Descriptions className="person-detail__assignment" column={{ xs: 1, sm: 2, lg: 3 }} items={[
      { key: 'assignment-status', label: '任职字段状态', children: assignmentStatusTag(row.assignment_status) },
      { key: 'company', label: '公司', children: row.current_company?.name ?? '未确认' },
      { key: 'department', label: '部门', children: row.current_department?.name ?? '未分配' },
      { key: 'position', label: '岗位', children: row.current_position?.name ?? '未分配' },
      { key: 'location', label: '工作地点', children: row.current_work_location?.name ?? '未指定' },
      { key: 'manager', label: '直属经理', children: row.current_manager?.name ?? '未分配' },
    ]} />
    {row.assignment_issue && <Alert className="person-detail__issue" type="warning" showIcon title="当前任职需核实" description={row.assignment_issue} />}
  </>;
}
