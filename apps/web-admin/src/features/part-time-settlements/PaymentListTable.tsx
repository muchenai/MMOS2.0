import { Pagination, Table, type TableProps } from 'antd';
import './payment-list.css';

export function PaymentListTable<Row extends { id: number }>({
  total, offset, changePage, ...table
}: TableProps<Row> & {
  total: number;
  offset: number;
  changePage: (offset: number) => void;
}) {
  return <div className="payment-list-results">
    <Table<Row> {...table} rowKey="id" size="small" pagination={false} className="payment-list-table" />
    <div className="payment-list-pager">
      <Pagination size="small" current={Math.floor(offset / 20) + 1} pageSize={20} total={total}
        showSizeChanger={false} showLessItems showTotal={count => `共 ${count} 条`}
        onChange={page => changePage((page - 1) * 20)} />
    </div>
  </div>;
}
