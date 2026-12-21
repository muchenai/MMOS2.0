import { useEffect, useMemo, useState } from 'react';
import { Button, Card, Space, Tabs, Typography } from 'antd';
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

function readTabFromUrl(): string | null {
  try {
    return new URLSearchParams(window.location.search).get('tab');
  } catch {
    return null;
  }
}

function syncTabToUrl(tabKey: string) {
  try {
    const url = new URL(window.location.href);
    if (url.searchParams.get('tab') === tabKey) return;
    url.searchParams.set('tab', tabKey);
    window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`);
  } catch {
    // ignore history error in non-standard environments
  }
}

export function HrContractsWorkspace({
  navigate,
  canViewOnboarding,
  canReadHistory,
  canViewTemplates,
  canManageTemplates,
}: HrContractsWorkspaceProps) {
  const [historyDrawerOpen, setHistoryDrawerOpen] = useState(false);

  const items = useMemo<NonNullable<TabsProps['items']>>(() => {
    const tabs: NonNullable<TabsProps['items']> = [];
    if (canViewOnboarding) {
      tabs.push({
        key: 'onboarding',
        label: '入职合同',
        children: <OnboardingContracts navigate={navigate} canReadHistory={canReadHistory} />,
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
    if (!canViewOnboarding && canReadHistory && canViewTemplates) {
      tabs.push({
        key: 'history',
        label: '历史合同',
        children: (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12, width: '100%', minWidth: 0 }}>
            <Card>
              <Space orientation="horizontal" wrap style={{ width: '100%', justifyContent: 'space-between' }}>
                <div>
                  <Typography.Title level={5} style={{ margin: 0 }}>
                    历史合同台账
                  </Typography.Title>
                  <Typography.Text type="secondary">
                    点击下方按钮打开历史合同台账抽屉，查看、补录或导出已归档的历史人员合同；关闭抽屉后仍停留在当前页面。
                  </Typography.Text>
                </div>
                <Button type="primary" onClick={() => setHistoryDrawerOpen(true)}>
                  打开历史合同台账
                </Button>
              </Space>
            </Card>
            {historyDrawerOpen && (
              <HistoricalContractsDrawer close={() => setHistoryDrawerOpen(false)} />
            )}
          </div>
        ),
      });
    }
    return tabs;
  }, [
    canViewOnboarding,
    canReadHistory,
    canViewTemplates,
    canManageTemplates,
    historyDrawerOpen,
    navigate,
  ]);

  const defaultTabKey = useMemo(() => {
    if (canViewOnboarding) return 'onboarding';
    if (canViewTemplates) return 'templates';
    return items[0]?.key ?? 'templates';
  }, [canViewOnboarding, canViewTemplates, items]);

  const [activeKey, setActiveKey] = useState<string>(() => {
    const fromUrl = readTabFromUrl();
    if (fromUrl && items.some(item => item.key === fromUrl)) {
      return fromUrl;
    }
    return defaultTabKey;
  });

  const resolvedKey = items.some(item => item.key === activeKey) ? activeKey : defaultTabKey;

  useEffect(() => {
    if (!canViewTemplates) return;
    syncTabToUrl(resolvedKey);
  }, [canViewTemplates, resolvedKey]);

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
        onChange={nextKey => {
          setActiveKey(nextKey);
          if (nextKey !== 'history') setHistoryDrawerOpen(false);
        }}
        destroyOnHidden
        items={items}
      />
    </div>
  );
}
