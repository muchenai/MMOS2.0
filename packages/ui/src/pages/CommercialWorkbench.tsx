import { useRef, type ReactNode } from "react";
import { Tabs, type TabsProps } from "antd";
import { DetailPageHeader } from "./DetailPageHeader";
import { PageHeader } from "./PageTemplates";
import { SummaryCards, type SummaryCard } from "../data/SummaryCards";
import { useStickyStack } from "../layout/useStickyStack";

const toolbar = ":scope > .commercial-work-card > .commercial-toolbar";
const statusTabs = ":scope > .commercial-work-card > .commercial-tabs";
const statusLayers = [statusTabs];
const listLayers = [toolbar, ":scope > .commercial-work-card > .erp-filter-panel", statusTabs];
const tabPanelLayers = [toolbar, statusTabs + " > .ant-tabs-nav"];

type ListCardProps = { label: string; toolbar: ReactNode; tabs?: TabsProps; children: ReactNode };

function useListStack(tabs: TabsProps | undefined, pinStatusTabs: boolean) {
  const page = useRef<HTMLElement>(null);
  const hasTabPanels = tabs?.items?.some(item => item?.children != null);
  useStickyStack(page, pinStatusTabs ? statusLayers : hasTabPanels ? tabPanelLayers : listLayers);
  return page;
}

function ListCard({ label, toolbar, tabs, children }: ListCardProps) {
  return <section className="commercial-work-card" aria-label={`${label}表格区`}>
    <div role="search" aria-label={`${label}筛选`} className="commercial-toolbar">{toolbar}</div>
    {tabs && <Tabs {...tabs} className="commercial-tabs" />}
    {children}
  </section>;
}

export function CommercialListPage({ pinStatusTabs = false, ...content }: ListCardProps & { pinStatusTabs?: boolean }) {
  const page = useListStack(content.tabs, pinStatusTabs);
  return <section ref={page} id="page-title" tabIndex={-1} aria-label={content.label} className="erp-workspace commercial-page">
    <ListCard {...content} />
  </section>;
}

export function CommercialWorkbench({ title, description, actions, stats, summary, toolbar, tabs, pinStatusTabs = false, children }: {
  title: string; description: string; actions?: ReactNode;
  stats: SummaryCard[];
  summary?: ReactNode;
  toolbar: ReactNode; tabs: TabsProps; pinStatusTabs?: boolean; children: ReactNode;
}) {
  const page = useListStack(tabs, pinStatusTabs);
  return <section ref={page} className={`erp-workspace commercial-page${pinStatusTabs ? " commercial-page--status-list" : ""}`}>
    <PageHeader title={title} description={description} actions={actions} />
    <SummaryCards items={stats} />
    {summary}
    <ListCard label={title} toolbar={toolbar} tabs={tabs}>{children}</ListCard>
  </section>;
}

export function CommercialDetail({ title, onBack, backLabel = "返回列表", children }: { title: string; onBack: () => void; backLabel?: string; children: ReactNode }) {
  return <section className="erp-workspace commercial-page" aria-label={title}>
    <DetailPageHeader title={title} back={{ label: backLabel, onClick: onBack }} />
    <div className="commercial-detail-body">{children}</div>
  </section>;
}
