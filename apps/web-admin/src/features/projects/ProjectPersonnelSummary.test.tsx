import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import ProjectPersonnelSummary from './ProjectPersonnelSummary';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));

beforeEach(() => {
  get.mockReset();
  get.mockResolvedValue({ data: { count: 2, people_count: 1, items: [{
    key: 'person:1', project_id: 12, project_code: 'TEST-12', project_name: '合成项目',
    name: '合成人员', employee_no: 'MCE00000001', position: '标注员', member_type: 'INTERNAL',
    work_types: ['标注'], special_plans: ['晨星计划'], training_stage: 'passed',
    onboarding_anomalies: ['MATERIAL_INCOMPLETE'], relation_review_state: 'NORMAL',
  }] }, response: new Response() });
});

it('shows project associations and distinct people with overlapping markers', async () => {
  const navigate = vi.fn();
  render(<AppProviders><ProjectPersonnelSummary navigate={navigate} /></AppProviders>);
  expect(await screen.findByRole('cell', { name: /合成人员/ })).toBeInTheDocument();
  expect(screen.getByText('共 1 人，2 条项目关系')).toBeInTheDocument();
  expect(screen.getByText('晨星计划')).toBeInTheDocument();
  expect(screen.getByText('培训通过')).toBeInTheDocument();
  expect(screen.getByText('资料不全')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'TEST-12 合成项目' }));
  expect(navigate).toHaveBeenCalledWith('/projects/12/personnel');
});

it('sends the entered name or number filter to the shared personnel query', async () => {
  render(<AppProviders><ProjectPersonnelSummary navigate={vi.fn()} /></AppProviders>);
  await screen.findByRole('cell', { name: /合成人员/ });
  const search = screen.getByRole('searchbox', { name: '搜索项目人员' });
  fireEvent.change(search, { target: { value: 'MCE00000001' } });
  fireEvent.keyDown(search, { key: 'Enter', code: 'Enter' });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/annotation-projects/project-personnel', expect.objectContaining({ params: { query: expect.objectContaining({ search: 'MCE00000001' }) } })));
});

it('opens the person history with all authorized projects selected from the summary', async () => {
  get.mockResolvedValueOnce({ data: { count: 1, people_count: 1, items: [{
    key: 'person:1', project_id: 12, project_code: 'TEST-12', project_name: '合成项目',
    name: '合成人员', employee_no: 'MCE00000001', position: '标注员', roles: ['标注员'],
    onboarding_id: 9,
  }] }, response: new Response() }).mockResolvedValueOnce({ data: {
    count: 0, items: [], projects: [{ id: 12, name: '合成项目' }],
  }, response: new Response() });
  const navigate = vi.fn();
  render(<AppProviders><ProjectPersonnelSummary navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '合成人员' }));
  expect(await screen.findByRole('combobox', { name: '历史产出项目' })).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(
    '/api/v1/annotation-projects/projects/{project_id}/personnel/{key}/output-history',
    expect.objectContaining({ params: { path: { project_id: 12, key: 'person:1' }, query: { offset: 0, limit: 20 } } }),
  );
  fireEvent.click(screen.getByRole('button', { name: '查看本次办理' }));
  expect(navigate).toHaveBeenCalledWith('/hr/onboarding/9');
});

it('translates English work type codes and deduplicates repeated labels', async () => {
  get.mockResolvedValueOnce({ data: { count: 1, people_count: 1, items: [{
    key: 'person:2', project_id: 12, project_code: 'TEST-12', project_name: '超长合成项目名称展示验证',
    name: '英文类型人员', employee_no: 'MCE00000002', position: '标注员', member_type: 'INTERNAL',
    work_types: ['ANNOTATION', '标注', 'TRIAL'], special_plans: [], training_stage: '',
    onboarding_anomalies: [], relation_review_state: 'NORMAL',
  }] }, response: new Response() });
  render(<AppProviders><ProjectPersonnelSummary navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('标注、试标')).toBeInTheDocument();
  expect(screen.queryByText(/ANNOTATION/)).not.toBeInTheDocument();
});
