import { useMemo, useState } from 'react';
import { Tabs } from 'antd';
import type { TabsProps } from 'antd';
import { OnboardingContracts } from './ContractsPage';
import { ContractDispatchRulesTab } from './ContractDispatchRulesTab';
import { ContractSigningEntitiesTab } from './ContractSigningEntitiesTab';
import { ContractTemplatesTab } from './ContractTemplatesTab';
import { HistoricalContractsDrawer } from './HistoricalContractsDrawer';

export interface HrContractsWorkspaceProps {
  navigate: (path: string) => void;
  canViewOnboarding: boolean;
  canReadHistory: boolean;
  canViewTemplates: boolean;
  canManageTemplates: boolean;
}

export function HrContractsWorkspace({
  navigate,
  canViewOnboarding,
  canReadHistory,
  canViewTemplates,
  canManageTemplates,
}: HrContractsWorkspaceProps) {
  const items = useMemo<NonNullable<TabsProps['items']>>(() => {
    const tabs: NonNullable<TabsProps['items']> = [];
    if (canViewOnboarding) {
      tabs.push({
        key: 'onboarding',
        label: '入职合同',
        children: <OnboardingContracts navigate={navigate} canReadHistory={canReadHistory} />,
      });
    } else if (canReadHistory) {
      tabs.push({
        key: 'history',
        label: '历史合同',
        children: <HistoricalContractsDrawer close={() => navigate('/')} />,
      });
    }
    if (canViewTemplates) {
      tabs.push(
        {
          key: 'templates',
          label: '合同模板库',
          children: <ContractTemplatesTab canManage={canManageTemplates} />,
        },
        {
          key: 'rules',
          label: '合同发送规则',
          children: <ContractDispatchRulesTab canManage={canManageTemplates} />,
        },
        {
          key: 'entities',
          label: '签约主体电子签配置',
          children: <ContractSigningEntitiesTab canManage={canManageTemplates} />,
        },
      );
    }
    return tabs;
  }, [canViewOnboarding, canReadHistory, canViewTemplates, canManageTemplates, navigate]);

  const [activeKey, setActiveKey] = useState<string>(() => items[0]?.key ?? 'templates');
  const resolvedKey = items.some(item => item.key === activeKey)
    ? activeKey
    : (items[0]?.key ?? 'templates');

  if (!canViewTemplates) {
    if (canViewOnboarding) {
      return <OnboardingContracts navigate={navigate} canReadHistory={canReadHistory} />;
    }
    return <HistoricalContractsDrawer close={() => navigate('/')} />;
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, width: '100%', minWidth: 0 }}>
      <Tabs
        activeKey={resolvedKey}
        onChange={setActiveKey}
        destroyOnHidden
        items={items}
      />
    </div>
  );
}
