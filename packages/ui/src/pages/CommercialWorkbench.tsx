import type { ReactNode } from "react";
import { Button, Tabs, type TabsProps } from "antd";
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

export function CommercialDetail({ title, onBack, children }: { title: string; onBack: () => void; children: ReactNode }) {
  return <section className="erp-workspace commercial-page" aria-label={title}>
    <div className="commercial-detail-header"><Button onClick={onBack}>返回列表</Button><h1>{title}</h1></div>
    <div className="commercial-detail-body">{children}</div>
  </section>;
}
