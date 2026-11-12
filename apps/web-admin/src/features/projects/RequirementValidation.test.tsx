import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import RequirementCreate from '../../pages/requirement-create';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post } }));
beforeEach(() => {
  get.mockReset().mockResolvedValue({ data: { count: 1, items: [{ id: 1, label: 'KH001 · 测试客户' }] }, response: new Response() });
  post.mockReset().mockResolvedValue({ data: { id: 91 }, response: new Response() });
});
async function mount() {
  const navigate = vi.fn();
  render(<RequirementCreate navigate={navigate} canViewList canViewCreatedRecord />);
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '客户' }));
  fireEvent.click(await screen.findByText('KH001 · 测试客户'));
  return navigate;
}
it.each(['', '   ', '　　'])('rejects blank required text %j at its fields and clears errors after correction', async blank => {
  const navigate = await mount();
  fireEvent.change(screen.getByLabelText('需求名称'), { target: { value: blank } });
  fireEvent.change(screen.getByLabelText('业务类型'), { target: { value: blank } });
  fireEvent.click(screen.getByRole('button', { name: '创建需求' }));
  expect(await screen.findByText('请填写需求名称')).toBeInTheDocument();
  expect(await screen.findByText('请填写业务类型')).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText('需求名称'), { target: { value: '有效需求' } });
  fireEvent.change(screen.getByLabelText('业务类型'), { target: { value: '标注' } });
  await waitFor(() => expect(screen.queryByText('请填写需求名称')).not.toBeInTheDocument());
  await waitFor(() => expect(screen.queryByText('请填写业务类型')).not.toBeInTheDocument());
  fireEvent.click(screen.getByRole('button', { name: '创建需求' }));
  await waitFor(() => expect(navigate).toHaveBeenCalled());
  expect(post).toHaveBeenCalledTimes(1);
});
it.each([['name', '需求名称'], ['business_type', '业务类型']])('maps server validation for %s to the field in Chinese without losing input', async (field, label) => {
  await mount();
  post.mockResolvedValue({ error: { detail: [{ loc: ['body', 'payload', field], type: 'string_too_short', msg: 'String should have at least 1 character' }] }, response: new Response(null, { status: 422 }) });
  fireEvent.change(screen.getByLabelText('需求名称'), { target: { value: '测试需求' } });
  fireEvent.change(screen.getByLabelText('业务类型'), { target: { value: '标注' } });
  fireEvent.click(screen.getByRole('button', { name: '创建需求' }));
  expect(await within(document.querySelector(`[data-field-key="${field}"]`) as HTMLElement).findByText(`请填写${label}`)).toBeInTheDocument();
  expect(screen.getByLabelText('需求名称')).toHaveValue('测试需求');
  expect(screen.queryByText(/String should/)).not.toBeInTheDocument();
});

it('keeps unknown validation errors visible at form level', async () => {
  await mount();
  post.mockResolvedValue({ error: { detail: [{ loc: ['body', 'unknown_field'], type: 'value_error', msg: 'Invalid value' }] }, response: new Response(null, { status: 422 }) });
  fireEvent.change(screen.getByLabelText('需求名称'), { target: { value: '测试需求' } });
  fireEvent.change(screen.getByLabelText('业务类型'), { target: { value: '标注' } });
  fireEvent.click(screen.getByRole('button', { name: '创建需求' }));
  expect(await screen.findByText('格式或取值不符合要求', { selector: '.ant-alert-title' })).toBeInTheDocument();
});
