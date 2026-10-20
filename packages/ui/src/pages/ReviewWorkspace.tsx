import type { ReactNode } from "react";
import { PageHeader } from "./PageTemplates";

/** Presentation only: callers retain all permission, validation and request logic. */
export function ReviewWorkspace({ title, description, actions, status, metadata, children, decision, history, stickyDecision = false, className = "" }: {
  title: string;
  description: string;
  actions: ReactNode;
  status: ReactNode;
  metadata: { key: string; label: string; value: ReactNode }[];
  children: ReactNode;
  decision: ReactNode;
  history: ReactNode;
  stickyDecision?: boolean;
  className?: string;
}) {
  return <section className={`erp-workspace review-workspace${className ? ` ${className}` : ""}`}>
    <PageHeader title={title} description={description} actions={actions} />
    <div className="review-context">
      <div className="review-context-status"><span>待办状态</span>{status}</div>
      <dl className="review-metadata">{metadata.map(item => <div key={item.key}><dt>{item.label}</dt><dd>{item.value}</dd></div>)}</dl>
    </div>
    <div className="review-body">
      <div className="review-reading">
        <section aria-label="本次提交资料" className="review-material">
          <div className="review-section-heading"><h2>本次提交资料</h2><p>保留本次提交时的内容，作为本轮审核依据。</p></div>
          {children}
        </section>
        <section aria-label="处理记录" className="review-history"><h2>处理记录</h2>{history}</section>
      </div>
      <aside aria-label="审核处理" className={`review-decision${stickyDecision ? " review-decision--compact" : ""}`}>
        {decision}
      </aside>
    </div>
  </section>;
}
