import { useRef, type ReactNode } from "react";
import { Tabs, type TabsProps } from "antd";
import { DetailPageHeader } from "./DetailPageHeader";
import { PageHeader } from "./PageTemplates";
import { SummaryCards, type SummaryCard } from "../data/SummaryCards";
import { useStickyStack } from "../layout/useStickyStack";

const toolbar = ":scope > .commercial-toolbar, :scope > .commercial-work-card > .commercial-toolbar";
const statusTabs = ":scope > .commercial-work-card > .commercial-tabs";
const statusLayers = [statusTabs];
const listLayers = [toolbar, statusTabs, ":scope > .commercial-work-card > .erp-filter-panel"];
const tabPanelLayers = [toolbar, statusTabs + " > .ant-tabs-nav"];

type ListCardProps = { label: string; toolbar?: ReactNode; tabs?: TabsProps; children?: ReactNode };

function ListToolbar({ label, children }: { label: string; children: ReactNode }) {
  return <div role="search" aria-label={`${label}筛选`} className="commercial-toolbar">{children}</div>;
}

function useListStack(tabs: TabsProps | undefined, pinStatusTabs: boolean, stickyLayers?: readonly string[]) {
  const page = useRef<HTMLElement>(null);
  const hasTabPanels = tabs?.items?.some(item => item?.children != null);
  useStickyStack(page, stickyLayers ?? (pinStatusTabs ? statusLayers : hasTabPanels ? tabPanelLayers : listLayers));
  return page;
}

function ListCard({ label, toolbar, tabs, children }: ListCardProps) {
  return <section className="commercial-work-card" aria-label={`${label}表格区`}>
    {toolbar && <ListToolbar label={label}>{toolbar}</ListToolbar>}
    {tabs && <Tabs {...tabs} className={["commercial-tabs", tabs.className].filter(Boolean).join(" ")} />}
    {children}
  </section>;
}

export function CommercialListPage({ className, pinStatusTabs = false, stickyLayers, toolbar, ...content }: ListCardProps & { className?: string; pinStatusTabs?: boolean; stickyLayers?: readonly string[] }) {
  const page = useListStack(content.tabs, pinStatusTabs, stickyLayers);
  return <section ref={page} id="page-title" tabIndex={-1} aria-label={content.label} className={["erp-workspace commercial-page erp-sticky-list erp-split-list", className].filter(Boolean).join(" ")}>
    {toolbar && <ListToolbar label={content.label}>{toolbar}</ListToolbar>}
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
