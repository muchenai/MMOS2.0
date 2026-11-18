import { useRef, type ReactNode } from "react";
import { Tabs, type TabsProps } from "antd";
import { DetailPageHeader } from "./DetailPageHeader";
import { PageHeader } from "./PageTemplates";
import { SummaryCards, type SummaryCard } from "../data/SummaryCards";
import { useStickyStack } from "../layout/useStickyStack";

const toolbar = ":scope > .commercial-work-card > .commercial-toolbar";
const statusTabs = ":scope > .commercial-work-card > .commercial-tabs";
const statusLayers = [statusTabs];
const listLayers = [toolbar, statusTabs];
const tabPanelLayers = [toolbar, statusTabs + " > .ant-tabs-nav"];

export function CommercialWorkbench({ title, description, actions, stats, summary, toolbar, tabs, pinStatusTabs = false, children }: {
  title: string; description: string; actions?: ReactNode;
  stats: SummaryCard[];
  summary?: ReactNode;
  toolbar: ReactNode; tabs: TabsProps; pinStatusTabs?: boolean; children: ReactNode;
}) {
  const page = useRef<HTMLElement>(null);
  const hasTabPanels = tabs.items?.some(item => item?.children != null);
  useStickyStack(page, pinStatusTabs ? statusLayers : hasTabPanels ? tabPanelLayers : listLayers);
  return <section ref={page} className={`erp-workspace commercial-page${pinStatusTabs ? " commercial-page--status-list" : ""}`}>
    <PageHeader title={title} description={description} actions={actions} />
    <SummaryCards items={stats} />
    {summary}
    <section className="commercial-work-card" aria-label={`${title}表格区`}>
      <div className="commercial-toolbar">{toolbar}</div>
      <Tabs {...tabs} className="commercial-tabs" />
      {children}
    </section>
  </section>;
}

export function CommercialDetail({ title, onBack, backLabel = "返回列表", children }: { title: string; onBack: () => void; backLabel?: string; children: ReactNode }) {
  return <section className="erp-workspace commercial-page" aria-label={title}>
    <DetailPageHeader title={title} back={{ label: backLabel, onClick: onBack }} />
    <div className="commercial-detail-body">{children}</div>
  </section>;
}
