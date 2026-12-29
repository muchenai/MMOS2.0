import { useEffect } from 'react';
import { Alert, Button } from 'antd';
import { EntityListPage, PageState } from '@mmos/ui';
import { ResourceState } from '../projects/ResourceState';
import { ApprovalListPage } from './ApprovalListPage';
import { OutingApprovalPage } from './OutingApprovalPage';
import {
  HR_APPROVAL_ROOT,
  lastApprovalReturnPath,
  rememberApprovalReturnPath,
  type ApprovalDefinition,
  type ApprovalDirectory,
} from './approvalSections';
import './approval-list.css';

const recordsLabels: Record<ApprovalDefinition['records_status'], string> = {
  SUPPORTED: '可查看审批记录',
  PENDING: '审批记录待接入',
  PAUSED: '接入暂缓',
  UNAVAILABLE: '当前环境配置不可用',
};

export function ApprovalSectionPage({ path, directory, navigate }: {
  path: string;
  directory: ApprovalDirectory;
  navigate: (path: string, options?: { replace?: boolean }) => void;
}) {
  const items = directory.data?.items ?? [];
  const lastPath = lastApprovalReturnPath();
  const resolvedItem =
    path === HR_APPROVAL_ROOT
      ? items.find(definition => definition.route === lastPath) ?? items[0]
      : items.find(definition => definition.route === path);

  useEffect(() => {
    if (!resolvedItem) return;
    rememberApprovalReturnPath(resolvedItem.route);
    if (path === HR_APPROVAL_ROOT) {
      navigate(resolvedItem.route, { replace: true });
    }
  }, [path, resolvedItem, navigate]);

  if (!directory.data) return <EntityListPage title="人事审批" showHeader={false}>
    <ResourceState error={directory.error} reload={directory.reload} errorTitle="审批目录读取失败" />
  </EntityListPage>;

  if (!resolvedItem) return <PageState state="forbidden" />;
  if (path === HR_APPROVAL_ROOT) return <PageState state="loading" />;
  if (resolvedItem.category === 'OUTING_REQUEST') return <OutingApprovalPage />;
  if (resolvedItem.can_read_records && resolvedItem.records_query_type) {
    return <ApprovalListPage key={resolvedItem.records_query_type} title={resolvedItem.name} description={recordsLabels.SUPPORTED}
      approvalType={resolvedItem.records_query_type} navigate={navigate} />;
  }
  return <EntityListPage title={resolvedItem.name} showHeader={false}>
    <Alert type={resolvedItem.records_status === 'UNAVAILABLE' ? 'warning' : 'info'}
      showIcon title={recordsLabels[resolvedItem.records_status]} description={resolvedItem.reason_text}
      action={resolvedItem.records_status === 'UNAVAILABLE' && <Button onClick={directory.reload}>重试</Button>} />
  </EntityListPage>;
}

export function LegacyOnboardingApproval({ canViewOnboarding, navigate }: {
  canViewOnboarding: boolean;
  navigate: (path: string) => void;
}) {
  return <EntityListPage title="入职办理" showHeader={false}>
    <Alert type="info" showIcon title="入职办理请使用入职清单"
      description={canViewOnboarding ? undefined : '当前账号没有查看入职清单的权限。'}
      action={canViewOnboarding && <Button onClick={() => navigate('/hr/onboarding')}>前往入职清单</Button>} />
  </EntityListPage>;
}
