import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { InvoiceLedger } from './FinanceLedgers';
import { fullFinanceAccess } from '../../test/financeFixtures';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
const { get } = vi.hoisted(() => ({get:vi.fn()}));
vi.mock('../../shared/api/client', () => ({erpApi:{GET:get}}));
// 开票申请页签仍以查看项目为前提（FIN-019 只解绑发票、回款台账）。
const caps = {...EMPTY_CAPABILITIES, finance_access:true, finance_fields:{invoice:fullFinanceAccess('invoice')}, operations:{'annotation.view_project':true}};
beforeEach(() => { vi.clearAllMocks(); window.history.replaceState(null,'','/invoices'); get.mockResolvedValue({data:{items:[],count:41},response:new Response()}); });
it('keeps one page focus target and pins the active invoice tab and filters', async () => {
  const { container } = render(<InvoiceLedger canManage={false} capabilities={caps} />);
  const page = screen.getByRole('region', { name: '开票' });
  expect(page).toHaveAttribute('tabindex', '-1');
  for (const [tab, column] of [['开票申请', '事项'], ['发票', '发票号码']]) {
    fireEvent.click(screen.getByRole('tab', { name: tab }));
    const header = await screen.findByRole('columnheader', { name: column });
    expect(page.querySelector('.erp-scroll-list-table')).toContainElement(header);
    expect(page.querySelector('.erp-scroll-list-pager')).toContainElement(screen.getByTitle('2'));
    expect([...container.querySelectorAll('#page-title')]).toEqual([page]);
    expect(screen.queryByRole('heading', { name: tab })).not.toBeInTheDocument();
    const filters = screen.getByRole('search');
    expect(page.querySelector('.erp-scroll-list-chrome')).toContainElement(filters);
    expect(filters).toContainElement(screen.getByRole('searchbox'));
    expect(screen.queryByRole('button', { name: /刷\s*新/ })).not.toBeInTheDocument();
  }
});
it('searches historical invoices directly by project keyword and keeps record pagination', async () => {
 render(<InvoiceLedger canManage={false} capabilities={caps} />);
 fireEvent.click(screen.getByRole('tab',{name:'发票'}));
 const input = await screen.findByPlaceholderText('项目名称或编号');
 await screen.findByTitle('2');
 expect(screen.getByRole('region', { name: '开票' }).querySelector('.erp-scroll-list-table')).toContainElement(screen.getByRole('columnheader', { name: '发票号码' }));
 expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
 expect(screen.queryByRole('button',{name:/刷\s*新/})).not.toBeInTheDocument();
 const before=get.mock.calls.length;
 fireEvent.change(input,{target:{value:' FIN-1 '}});
 expect(get.mock.calls).toHaveLength(before);
 fireEvent.click(screen.getByRole('button',{name:/搜\s*索/}));
 await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({project_search:'FIN-1',offset:0}));
 fireEvent.click(screen.getByTitle('2'));
 await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({project_search:'FIN-1',offset:20}));
 fireEvent.change(input,{target:{value:''}});
 fireEvent.keyDown(input,{key:'Enter',code:'Enter'});
 await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({project_search:'',offset:0}));
});
