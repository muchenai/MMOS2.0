import { Empty } from 'antd';
import { EntityListPage } from '@mmos/ui';
import { ApprovalListPage } from './ApprovalListPage';
import type { ApprovalSection } from './approvalSections';

export function ApprovalSectionPage({ section, navigate }: { section: ApprovalSection; navigate: (path: string) => void }) {
  if (section.approvalType) return <ApprovalListPage title={`${section.label}审批`} approvalType={section.approvalType} navigate={navigate} />;
  return <EntityListPage title="入职审批" description="查看员工入职审批。">
    <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无入职审批" />
  </EntityListPage>;
}
