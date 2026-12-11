import { Form } from 'antd';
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
  const originalScrollIntoView = Element.prototype.scrollIntoView;
  const scrollIntoView = vi.fn();
  Element.prototype.scrollIntoView = scrollIntoView;
  try {
    await mount();
    post.mockResolvedValue({ error: { detail: [{ loc: ['body', 'unknown_field'], type: 'value_error', msg: 'Invalid value' }] }, response: new Response(null, { status: 422 }) });
    fireEvent.change(screen.getByLabelText('需求名称'), { target: { value: '测试需求' } });
    fireEvent.change(screen.getByLabelText('业务类型'), { target: { value: '标注' } });
    fireEvent.click(screen.getByRole('button', { name: '创建需求' }));
    expect(await screen.findByText('格式或取值不符合要求', { selector: '.ant-alert-title' })).toBeInTheDocument();
    await waitFor(() => expect(scrollIntoView).toHaveBeenCalled());
  } finally {
    Element.prototype.scrollIntoView = originalScrollIntoView;
  }
});

it.each(['javascript:alert(1)', 'not-a-url', 'http://not-a-url'])('rejects invalid rule_document_url %j before submitting', async badUrl => {
  await mount();
  fireEvent.change(screen.getByLabelText('需求名称'), { target: { value: '测试需求' } });
  fireEvent.change(screen.getByLabelText('业务类型'), { target: { value: '标注' } });
  fireEvent.change(screen.getByLabelText('规则文档'), { target: { value: badUrl } });
  fireEvent.click(screen.getByRole('button', { name: '创建需求' }));
  expect(await within(document.querySelector('[data-field-key="rule_document_url"]') as HTMLElement).findByText('文档链接须为有效 HTTP(S) 地址')).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it('centers the first invalid field when client-side validation fails on rule_document_url', async () => {
  const realUseForm = Form.useForm;
  const scrollToField = vi.fn();
  const useFormSpy = vi.spyOn(Form, 'useForm').mockImplementation(((...args: Parameters<typeof Form.useForm>) => {
    const [instance] = realUseForm(...args);
    const originalScroll = instance.scrollToField;
    instance.scrollToField = ((...scrollArgs: Parameters<typeof instance.scrollToField>) => {
      scrollToField(...scrollArgs);
      return originalScroll(...scrollArgs);
    }) as typeof instance.scrollToField;
    return [instance];
  }) as typeof Form.useForm);
  try {
    await mount();
    fireEvent.change(screen.getByLabelText('需求名称'), { target: { value: '测试需求' } });
    fireEvent.change(screen.getByLabelText('业务类型'), { target: { value: '标注' } });
    fireEvent.change(screen.getByLabelText('规则文档'), { target: { value: 'not-a-url' } });
    fireEvent.click(screen.getByRole('button', { name: '创建需求' }));
    expect(await within(document.querySelector('[data-field-key="rule_document_url"]') as HTMLElement).findByText('文档链接须为有效 HTTP(S) 地址')).toBeInTheDocument();
    await waitFor(() => expect(scrollToField).toHaveBeenCalledWith(
      ['rule_document_url'],
      expect.objectContaining({ block: 'center' }),
    ));
  } finally {
    useFormSpy.mockRestore();
  }
});

it('rejects invalid requirement_code and inverted resource dates on the client', async () => {
  await mount();
  fireEvent.change(screen.getByLabelText('需求名称'), { target: { value: '测试需求' } });
  fireEvent.change(screen.getByLabelText('业务类型'), { target: { value: '标注' } });
  fireEvent.change(screen.getByLabelText('需求 ID'), { target: { value: '-非法@#ID!' } });
  const start = screen.getByLabelText('资源开始日期');
  const end = screen.getByLabelText('资源结束日期');
  fireEvent.change(start, { target: { value: '2026-12-20' } });
  fireEvent.keyDown(start, { key: 'Enter' });
  fireEvent.blur(start);
  fireEvent.change(end, { target: { value: '2026-12-01' } });
  fireEvent.keyDown(end, { key: 'Enter' });
  fireEvent.blur(end);
  fireEvent.click(screen.getByRole('button', { name: '创建需求' }));
  expect(await within(document.querySelector('[data-field-key="requirement_code"]') as HTMLElement).findByText('仅限字母、数字、连字符，以字母或数字开头')).toBeInTheDocument();
  expect(await within(document.querySelector('[data-field-key="resource_end_date"]') as HTMLElement).findByText('结束日期不能早于开始日期')).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it.each([
  ['rule_document_url', '文档链接须为有效 HTTP(S) 地址'],
  ['resource_end_date', '结束日期不能早于开始日期'],
])('maps server 422 message to %s field inline', async (field, message) => {
  await mount();
  post.mockResolvedValue({ error: { detail: message }, response: new Response(null, { status: 422 }) });
  fireEvent.change(screen.getByLabelText('需求名称'), { target: { value: '测试需求' } });
  fireEvent.change(screen.getByLabelText('业务类型'), { target: { value: '标注' } });
  fireEvent.click(screen.getByRole('button', { name: '创建需求' }));
  expect(await within(document.querySelector(`[data-field-key="${field}"]`) as HTMLElement).findByText(message)).toBeInTheDocument();
});

it('maps server requirement_code pattern mismatch to an actionable hint', async () => {
  await mount();
  post.mockResolvedValue({ error: { detail: [{ loc: ['body', 'payload', 'requirement_code'], type: 'string_pattern_mismatch', msg: 'String should match pattern' }] }, response: new Response(null, { status: 422 }) });
  fireEvent.change(screen.getByLabelText('需求名称'), { target: { value: '测试需求' } });
  fireEvent.change(screen.getByLabelText('业务类型'), { target: { value: '标注' } });
  fireEvent.click(screen.getByRole('button', { name: '创建需求' }));
  expect(await within(document.querySelector('[data-field-key="requirement_code"]') as HTMLElement).findByText('仅限字母、数字、连字符，以字母或数字开头')).toBeInTheDocument();
});
