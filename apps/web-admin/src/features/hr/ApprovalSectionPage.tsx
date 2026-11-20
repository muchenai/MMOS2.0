import { Alert, Button, Tag } from 'antd';
import { EntityListPage, PageState } from '@mmos/ui';
import { ResourceState } from '../projects/ResourceState';
import { ApprovalListPage } from './ApprovalListPage';
import { OutingApprovalPage } from './OutingApprovalPage';
import { HR_APPROVAL_ROOT, type ApprovalDefinition, type ApprovalDirectory } from './approvalSections';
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
  navigate: (path: string) => void;
}) {
  if (!directory.data) return <EntityListPage title="人事审批">
    <ResourceState error={directory.error} reload={directory.reload} errorTitle="审批目录读取失败" />
  </EntityListPage>;

  if (path === HR_APPROVAL_ROOT) return <EntityListPage title="人事审批">
    <ul className="hr-approval-directory">
      {directory.data.items.map(item => (
        <li key={item.category}>
          <Button type="link" onClick={() => navigate(item.route)}>{item.name}</Button>
          <Tag color={item.records_status === 'SUPPORTED' ? 'green' : undefined}>{recordsLabels[item.records_status]}</Tag>
        </li>
      ))}
    </ul>
  </EntityListPage>;

  const item = directory.data.items.find(definition => definition.route === path);
  if (!item) return <PageState state="forbidden" />;
  if (item.category === 'OUTING_REQUEST') return <OutingApprovalPage />;
  if (item.can_read_records && item.records_query_type) {
    return <ApprovalListPage title={item.name} description={recordsLabels.SUPPORTED}
      approvalType={item.records_query_type} navigate={navigate} />;
  }
  return <EntityListPage title={item.name}>
    <Alert type={item.records_status === 'UNAVAILABLE' ? 'warning' : 'info'}
      showIcon title={recordsLabels[item.records_status]} description={item.reason_text}
      action={item.records_status === 'UNAVAILABLE' && <Button onClick={directory.reload}>重试</Button>} />
  </EntityListPage>;
}

export function LegacyOnboardingApproval({ canViewOnboarding, navigate }: {
  canViewOnboarding: boolean;
  navigate: (path: string) => void;
}) {
  return <EntityListPage title="入职办理">
    <Alert type="info" showIcon title="入职办理请使用入职清单"
      description={canViewOnboarding ? undefined : '当前账号没有查看入职清单的权限。'}
      action={canViewOnboarding && <Button onClick={() => navigate('/hr/onboarding')}>前往入职清单</Button>} />
  </EntityListPage>;
}
