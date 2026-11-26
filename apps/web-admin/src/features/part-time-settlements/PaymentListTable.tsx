import { Pagination, Table, type TableProps } from 'antd';
import type { RefObject } from 'react';
import { ledgerSlot } from '../../shared/finance/ledgerSlot';
import './payment-list.css';

export function PaymentListTable<Row extends { id: number }>({
  total, offset, changePage, pager, ...table
}: TableProps<Row> & {
  total: number;
  offset: number;
  changePage: (offset: number) => void;
  /** Frame footer slot; without it the pager stays under the table. */
  pager?: RefObject<HTMLDivElement | null>;
}) {
  const current = Math.floor(offset / 20) + 1;
  const onChange = (page: number) => changePage((page - 1) * 20);
  const grid = <Table<Row> {...table} rowKey="id" size="small" pagination={false} className="payment-list-table" />;
  if (pager) return <>
    {grid}
    {ledgerSlot(pager, <>
      <Pagination size="small" current={current} pageSize={20} total={total} showSizeChanger={false} showLessItems onChange={onChange} />
      <span className="erp-scroll-list-total">共 {total} 条</span>
    </>)}
  </>;
  return <div className="payment-list-results">
    {grid}
    <div className="payment-list-pager">
      <Pagination size="small" current={current} pageSize={20} total={total}
        showSizeChanger={false} showLessItems showTotal={count => `共 ${count} 条`}
        onChange={onChange} />
    </div>
  </div>;
}
