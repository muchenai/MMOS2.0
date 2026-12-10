import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { Schema } from '../projects/api';
import { PersonBasicPanel } from './PersonBasicPanel';

const baseRow: Schema['PersonDetail'] = {
  person_id: 2,
  employee_no: 'MCE00000002',
  name: '肖顺',
  person_type: 'INTERNAL',
  status: 'ACTIVE',
  employment_status: 'EMPLOYED',
  probation_status: 'REGULAR',
  personnel_stage: 'REGULAR',
  onboarding_contract_status: null,
  on_duty_days: 718,
  conversion_date: null,
  organization_id: null,
  position_id: null,
  position_name: null,
  manager_id: null,
  hire_date: null,
  probation_start_date: '2024-12-23',
  first_work_date: null,
  special_plans: [],
  employment_type: 'FULL_TIME',
  current_manager: null,
  current_company: null,
  current_department: null,
  current_position: null,
  current_work_location: null,
  assignment_version: 1,
  assignment_status: 'VALID',
  assignment_issue: null,
  monthly_cost_label: {
    delivery_line: '',
    month: '2026-12',
    label: '',
    pending: false,
    source: 'NONE',
    version: 0,
  },
  monthly_cost_label_options: [],
  can_edit_monthly_cost_label: false,
  job_level: '',
  workExperienceSummary: null,
  created_at: '2024-12-23T08:00:00+08:00',
  dossier: null,
  benefits: null,
  projects: [],
  feishu_source: null,
};

describe('PersonBasicPanel', () => {
  it('falls back to probation_start_date when hire_date is empty', () => {
    render(<PersonBasicPanel row={baseRow} />);
    expect(screen.getAllByText('2024-12-23')).toHaveLength(2);
  });

  it('keeps formal hire_date when both hire_date and probation_start_date exist', () => {
    render(<PersonBasicPanel row={{ ...baseRow, hire_date: '2024-11-01' }} />);
    expect(screen.getByText('2024-11-01')).toBeInTheDocument();
    expect(screen.getByText('2024-12-23')).toBeInTheDocument();
  });
});
