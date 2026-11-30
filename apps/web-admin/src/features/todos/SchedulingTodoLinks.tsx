import { useCallback, useEffect } from 'react';
import { Button, Space } from 'antd';
import { useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { TODO_CHANGED } from './api';
import { schedulingApi } from '../personnel-scheduling/api';
export function SchedulingTodoLinks({ navigate }: { navigate: (path: string) => void }) {
  const counts = useResource(
    useCallback((signal) => schedulingApi.counts(signal), []),
    { refreshOnPermissionsChanged: true },
  );
  useEffect(() => {
    window.addEventListener(TODO_CHANGED, counts.reload);
    return () => window.removeEventListener(TODO_CHANGED, counts.reload);
  }, [counts.reload]);
  if (!counts.data) return <ResourceState error={counts.error} reload={counts.reload} />;
  return (
    <Space wrap>
      <Button onClick={() => navigate('/project-people?view=requests&todo=confirm')}>
        人员调配待确认（{counts.data.confirm}）
      </Button>
      <Button onClick={() => navigate('/project-people?view=cases')}>
        实际用人待补办（{counts.data.backfill}）
      </Button>
      <Button onClick={() => navigate('/project-people?view=requests&todo=return')}>
        短期使用待归还（{counts.data.returns}）
      </Button>
    </Space>
  );
}
