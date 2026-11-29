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
