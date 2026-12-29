import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { requirementGroups } from '../../features/projects/fieldDefinitions';
import { RequirementCreatePage } from './index';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post } }));

beforeEach(() => {
  vi.clearAllMocks();
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
});

it('shows clear placeholders on all text, multiline, number, and url inputs matching field definitions', async () => {
  render(
    <AppProviders>
      <RequirementCreatePage navigate={vi.fn()} canViewList canViewCreatedRecord />
    </AppProviders>,
  );

  await waitFor(() => expect(get).toHaveBeenCalled());

  expect(screen.getByLabelText('需求原文')).toHaveAttribute(
    'placeholder',
    '粘贴需求原文，点击下方「识别填充」可自动解析字段',
  );
  expect(screen.getByLabelText('需求 ID')).toHaveAttribute('placeholder', '例如 REQ-2026-001');

  const textFields = requirementGroups
    .flatMap(group => group.fields)
    .filter(field => !['select', 'bool', 'date', 'datetime'].includes(field.kind ?? ''));

  for (const field of textFields) {
    expect(field.placeholder, `field ${field.name} should define placeholder`).toBeTruthy();
    expect(screen.getByLabelText(field.label)).toHaveAttribute('placeholder', field.placeholder);
  }
});
