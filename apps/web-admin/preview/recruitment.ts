import { previewProjects } from '../../../tests/e2e/fixtures/preview/project-catalog';
import { employees, type Row } from './contractSamples';

export const recruitmentCapabilities = {
  can_submit: true,
  can_review: true,
  can_assign: true,
  can_reassign: true,
  can_resubmit: true,
  can_retry: false,
};
const choices = (names: string[], first = 1) => names.map((name, i) => ({ id: i + first, name }));
export const recruitmentOptions = {
  applicant_id: 1,
  applicant_name: '陈宁',
  department_id: 2,
  department_name: '数据交付一部',
  capabilities: recruitmentCapabilities,
  positions: choices(['语音质检员', '图像标注工程师', '语料审核员'], 3),
  work_locations: choices(['杭州交付中心', '苏州协作中心', '远程办公']),
  ownerships: previewProjects.map((p) => ({ id: p.project_id, type: 'PROJECT', name: p.project_name })),
  reviewers: choices(employees, 7),
  hr_people: choices(['顾禾', '宋言'], 10),
  conditional_fields: ['project_overview', 'confidentiality'],
  required_conditional_fields: [],
  fixed_options: {
    capability_direction: ['AI', '数据质检'],
    priority: ['常规招聘', '紧急招聘'],
    employment_types: ['全职', '实习', '兼职'],
    currently_employed: ['不限'],
    majors: ['不限', '计算机'],
    institution_levels: ['不限'],
    keywords: ['不限', '图像标注'],
    gender: ['不限'],
    job_hopping: ['不限'],
    education: ['不限', '本科'],
    experience: ['不限', '1年以上'],
    confidentiality: ['L1', 'L2'],
  },
};
export function recruitRecord(record: Row, index: number): Row {
  const p = previewProjects[index % previewProjects.length],
    pos = recruitmentOptions.positions[index % 3];
  const form = {
    ...(record.form as Row),
    headcount: index + 2,
    deadline: '2026-12-18',
    ownership_id: p.project_id,
    ownership_type: 'PROJECT',
    department_id: 2,
    position_id: pos.id,
    work_location_ids: [(index % 3) + 1],
    employment_types: ['全职'],
    project_overview: p.project_name + '批次扩充交付组',
    capability_direction: 'AI',
    priority: '常规招聘',
    confidentiality: 'L2',
  };
  const status = ['PENDING_REVIEW', 'PENDING_ASSIGNMENT', 'ACTIVE'][index % 3];
  return {
    ...record,
    form,
    capabilities: {
      ...recruitmentCapabilities,
      can_review: status === 'PENDING_REVIEW',
      can_assign: status === 'PENDING_ASSIGNMENT',
    },
    status,
    headcount: form.headcount,
    deadline: form.deadline,
    position_name: pos.name,
    ownership_name: p.project_name,
    applicant_name: p.pm_name,
    department_name: '数据交付一部',
    ended_at: null,
    end_reason: '',
    rejection_reason: '',
    external_number: 'DEMO-HR-00' + (index + 1),
  };
}
