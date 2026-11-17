import type { ReactNode } from "react";
import { Tabs, type TabsProps } from "antd";
import { DetailPageHeader } from "./DetailPageHeader";
import { PageHeader } from "./PageTemplates";
import { SummaryCards, type SummaryCard } from "../data/SummaryCards";

export function CommercialWorkbench({ title, description, actions, stats, summary, toolbar, tabs, children }: {
  title: string; description: string; actions?: ReactNode;
  stats: SummaryCard[];
  summary?: ReactNode;
  toolbar: ReactNode; tabs: TabsProps; children: ReactNode;
}) {
  return <section className="erp-workspace commercial-page">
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
