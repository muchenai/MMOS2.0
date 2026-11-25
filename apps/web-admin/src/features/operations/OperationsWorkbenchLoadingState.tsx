import { Skeleton } from 'antd';
import './operations.css';

export function OperationsWorkbenchLoadingState() {
  return (
    <section
      className="operations-workbench operations-workbench-loading"
      aria-busy="true"
      aria-label="工作台正在加载"
    >
      <Skeleton active paragraph={{ rows: 6 }} />
    </section>
  );
}
