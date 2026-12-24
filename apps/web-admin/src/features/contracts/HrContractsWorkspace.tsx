import { useEffect, useMemo, useState } from 'react';
import { Button, Card, Segmented, Space, Tabs, Typography } from 'antd';
import type { TabsProps } from 'antd';
import { CertificateBatchDispatchModal } from './CertificateBatchDispatchModal';
import { CertificateRecordsTab } from './CertificateRecordsTab';
import { CertificateTemplatesTab } from './CertificateTemplatesTab';
import {
  ContractBatchDispatchModal,
  type BatchDispatchSeedPerson,
} from './ContractBatchDispatchModal';
import { ContractDispatchBatchesTab } from './ContractDispatchBatchesTab';
import { ContractDispatchRulesTab } from './ContractDispatchRulesTab';
import { ContractInternRetentionTab } from './ContractInternRetentionTab';
import { ContractPartTimeExceptionsTab } from './ContractPartTimeExceptionsTab';
import { ContractSigningEntitiesTab } from './ContractSigningEntitiesTab';
import { ContractSpecialScenariosTab } from './ContractSpecialScenariosTab';
import { ContractTemplatesTab } from './ContractTemplatesTab';
import { OnboardingContracts } from './ContractsPage';
import { ExternalFadadaClaimModal } from './ExternalFadadaClaimModal';
import { HistoricalContractsDrawer } from './HistoricalContractsDrawer';
import { SchoolDocumentsTab } from './SchoolDocumentsTab';
import './contracts.css';

export interface HrContractsWorkspaceProps {
  navigate: (path: string) => void;
  canViewOnboarding: boolean;
  canReadHistory: boolean;
  canViewTemplates: boolean;
  canManageTemplates: boolean;
  canDispatchContracts?: boolean;
  canAddHistorical?: boolean;
  canViewCertTemplates?: boolean;
  canManageCertTemplates?: boolean;
  canIssueCertificates?: boolean;
  canManageSchoolDocs?: boolean;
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
  canDispatchContracts = false,
  canAddHistorical = false,
  canViewCertTemplates = false,
  canManageCertTemplates = false,
  canIssueCertificates = false,
  canManageSchoolDocs = false,
}: HrContractsWorkspaceProps) {
  const [historyDrawerOpen, setHistoryDrawerOpen] = useState(false);
  const [batchModalOpen, setBatchModalOpen] = useState(false);
  const [batchInitialTemplateId, setBatchInitialTemplateId] = useState<number | null>(null);
  const [batchInitialPeople, setBatchInitialPeople] = useState<BatchDispatchSeedPerson[]>([]);
  const [claimModalOpen, setClaimModalOpen] = useState(false);
  const [certBatchModalOpen, setCertBatchModalOpen] = useState(false);
  const [certBatchInitialTemplateId, setCertBatchInitialTemplateId] = useState<number | null>(null);
  const [batchesVersion, setBatchesVersion] = useState(0);
  const [retentionVersion, setRetentionVersion] = useState(0);
  const [partTimeVersion, setPartTimeVersion] = useState(0);
  const [certRecordsVersion, setCertRecordsVersion] = useState(0);

  const showWorkspaceTabs =
    canViewTemplates ||
    canDispatchContracts ||
    canViewCertTemplates ||
    canIssueCertificates ||
    canManageSchoolDocs;

  const items = useMemo<NonNullable<TabsProps['items']>>(() => {
    const tabs: NonNullable<TabsProps['items']> = [];
    if (canViewOnboarding) {
      tabs.push({
        key: 'onboarding',
        label: '入职合同',
        children: (
          <OnboardingContracts
            navigate={navigate}
            canReadHistory={canReadHistory}
            canDispatchContracts={canDispatchContracts}
            onOpenBatchDispatch={() => {
              setBatchInitialTemplateId(null);
              setBatchInitialPeople([]);
              setBatchModalOpen(true);
            }}
            onOpenExternalClaim={() => setClaimModalOpen(true)}
          />
        ),
      });
    }
    if (canDispatchContracts || canReadHistory) {
      tabs.push({
        key: 'batches',
        label: '批量发送记录',
        children: (
          <ContractDispatchBatchesTab
            key={batchesVersion}
            canDispatch={canDispatchContracts}
            onOpenNewBatch={() => {
              setBatchInitialTemplateId(null);
              setBatchInitialPeople([]);
              setBatchModalOpen(true);
            }}
            onOpenExternalClaim={() => setClaimModalOpen(true)}
          />
        ),
      });
      tabs.push(
        {
          key: 'intern-retentions',
          label: '实习留任管理',
          children: (
            <ContractInternRetentionTab
              key={retentionVersion}
              canDispatch={canDispatchContracts}
              onDispatchDraft={seed => {
                setBatchInitialTemplateId(null);
                setBatchInitialPeople([seed]);
                setBatchModalOpen(true);
              }}
            />
          ),
        },
        {
          key: 'part-time-exceptions',
          label: '兼职合同审批',
          children: (
            <ContractPartTimeExceptionsTab
              key={partTimeVersion}
              canDispatch={canDispatchContracts}
              onDispatchException={seed => {
                setBatchInitialTemplateId(null);
                setBatchInitialPeople([seed]);
                setBatchModalOpen(true);
              }}
            />
          ),
        },
        {
          key: 'special-scenarios',
          label: '合同变更与补录',
          children: (
            <ContractSpecialScenariosTab
              canDispatch={canDispatchContracts}
              canAddHistorical={canAddHistorical}
            />
          ),
        },
      );
    }
    if (canViewTemplates) {
      tabs.push(
        {
          key: 'templates',
          label: '合同模板库',
          children: (
            <ContractTemplatesTab
              canManage={canManageTemplates}
              canDispatch={canDispatchContracts}
              onBatchDispatchTemplate={tpl => {
                setBatchInitialTemplateId(tpl.id);
                setBatchInitialPeople([]);
                setBatchModalOpen(true);
              }}
            />
          ),
        },
        {
          key: 'rules',
          label: '合同发送规则',
          children: <ContractDispatchRulesTab canManage={canManageTemplates} />,
        },
        {
          key: 'entities',
          label: '签约主体设置',
          children: <ContractSigningEntitiesTab canManage={canManageTemplates} />,
        },
      );
    }
    if (canViewCertTemplates) {
      tabs.push({
        key: 'certificate-templates',
        label: '证明模板库',
        children: (
          <CertificateTemplatesTab
            canManage={canManageCertTemplates}
            canIssue={canIssueCertificates}
            onBatchDispatchTemplate={tpl => {
              setCertBatchInitialTemplateId(tpl.id);
              setCertBatchModalOpen(true);
            }}
          />
        ),
      });
    }
    if (canIssueCertificates || canReadHistory) {
      tabs.push({
        key: 'certificate-records',
        label: '证明办理记录',
        children: (
          <CertificateRecordsTab
            key={certRecordsVersion}
            canIssue={canIssueCertificates}
            onOpenBatchDispatch={() => {
              setCertBatchInitialTemplateId(null);
              setCertBatchModalOpen(true);
            }}
          />
        ),
      });
    }
    if (canManageSchoolDocs || canReadHistory) {
      tabs.push({
        key: 'school-documents',
        label: '学校原件',
        children: <SchoolDocumentsTab canManage={canManageSchoolDocs} />,
      });
    }
    if (!canViewOnboarding && canReadHistory && showWorkspaceTabs) {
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
    canDispatchContracts,
    canAddHistorical,
    canViewCertTemplates,
    canManageCertTemplates,
    canIssueCertificates,
    canManageSchoolDocs,
    showWorkspaceTabs,
    historyDrawerOpen,
    batchesVersion,
    retentionVersion,
    partTimeVersion,
    certRecordsVersion,
    navigate,
  ]);

  const configTabKeys = useMemo(
    () => new Set(['templates', 'rules', 'entities', 'certificate-templates']),
    [],
  );
  const hasOpsTabs = items.some(item => !configTabKeys.has(item.key));
  const hasConfigTabs = items.some(item => configTabKeys.has(item.key));
  const hasGroupedTabs = hasOpsTabs && hasConfigTabs;

  const defaultTabKey = useMemo(() => {
    if (canViewOnboarding) return 'onboarding';
    if (canDispatchContracts && !canViewTemplates) return 'batches';
    if (canViewTemplates) return 'templates';
    return items[0]?.key ?? 'batches';
  }, [canViewOnboarding, canDispatchContracts, canViewTemplates, items]);

  const [activeKey, setActiveKey] = useState<string>(() => {
    const fromUrl = readTabFromUrl();
    if (fromUrl && items.some(item => item.key === fromUrl)) {
      return fromUrl;
    }
    return defaultTabKey;
  });
  const [lastOpsTab, setLastOpsTab] = useState<string | null>(() => {
    const fromUrl = readTabFromUrl();
    return fromUrl && items.some(item => item.key === fromUrl && !configTabKeys.has(item.key))
      ? fromUrl
      : null;
  });
  const [lastConfigTab, setLastConfigTab] = useState<string | null>(() => {
    const fromUrl = readTabFromUrl();
    return fromUrl && items.some(item => item.key === fromUrl && configTabKeys.has(item.key))
      ? fromUrl
      : null;
  });

  const resolvedKey = items.some(item => item.key === activeKey) ? activeKey : defaultTabKey;
  const resolvedSection: 'ops' | 'config' = configTabKeys.has(resolvedKey) ? 'config' : 'ops';
  const validLastConfigTab =
    lastConfigTab && items.some(item => item.key === lastConfigTab) ? lastConfigTab : null;
  const validLastOpsTab =
    lastOpsTab && items.some(item => item.key === lastOpsTab) ? lastOpsTab : null;
  const visibleItems = useMemo(
    () =>
      hasGroupedTabs
        ? items.filter(item => (configTabKeys.has(item.key) ? 'config' : 'ops') === resolvedSection)
        : items,
    [items, configTabKeys, resolvedSection, hasGroupedTabs],
  );

  useEffect(() => {
    if (!showWorkspaceTabs) return;
    syncTabToUrl(resolvedKey);
  }, [showWorkspaceTabs, resolvedKey]);

  if (!showWorkspaceTabs) {
    if (canViewOnboarding) {
      return <OnboardingContracts navigate={navigate} canReadHistory={canReadHistory} />;
    }
    return <HistoricalContractsDrawer close={() => navigate('/')} />;
  }

  return (
    <div className="hr-contracts-workspace">
      {hasGroupedTabs && (
        <Segmented
          style={{ marginBottom: 8 }}
          value={resolvedSection}
          onChange={value => {
            const nextSection = value as 'ops' | 'config';
            const remembered = nextSection === 'config' ? validLastConfigTab : validLastOpsTab;
            const first = items.find(item =>
              remembered
                ? item.key === remembered
                : nextSection === 'config'
                  ? configTabKeys.has(item.key)
                  : !configTabKeys.has(item.key),
            );
            if (first) {
              setActiveKey(String(first.key));
              if (String(first.key) !== 'history') setHistoryDrawerOpen(false);
            }
          }}
          options={[
            ...(hasOpsTabs ? [{ value: 'ops', label: '办理' }] : []),
            ...(hasConfigTabs ? [{ value: 'config', label: '配置' }] : []),
          ]}
        />
      )}
      <Tabs
        style={{ width: '100%', maxWidth: '100%', minWidth: 0 }}
        tabBarGutter={16}
        activeKey={resolvedKey}
        onChange={nextKey => {
          setActiveKey(nextKey);
          if (configTabKeys.has(nextKey)) setLastConfigTab(nextKey);
          else setLastOpsTab(nextKey);
          if (nextKey !== 'history') setHistoryDrawerOpen(false);
        }}
        destroyOnHidden
        items={visibleItems}
      />
      {canDispatchContracts && (
        <>
          <ContractBatchDispatchModal
            open={batchModalOpen}
            entrySource="CONTRACT_MANAGEMENT"
            initialTemplateId={batchInitialTemplateId}
            initialPeople={batchInitialPeople}
            onClose={() => {
              setBatchModalOpen(false);
              setBatchInitialPeople([]);
            }}
            onDispatched={() => {
              setBatchesVersion(v => v + 1);
              setRetentionVersion(v => v + 1);
              setPartTimeVersion(v => v + 1);
            }}
          />
          <ExternalFadadaClaimModal
            open={claimModalOpen}
            onClose={() => setClaimModalOpen(false)}
            onClaimed={() => {
              setBatchesVersion(v => v + 1);
            }}
          />
        </>
      )}
      {canIssueCertificates && (
        <CertificateBatchDispatchModal
          open={certBatchModalOpen}
          initialTemplateId={certBatchInitialTemplateId}
          onClose={() => setCertBatchModalOpen(false)}
          onCompleted={() => {
            setCertRecordsVersion(v => v + 1);
          }}
        />
      )}
    </div>
  );
}
