import { useRef, type ReactNode } from "react";
import { useStickyStack } from "../layout/useStickyStack";
import { DetailPageHeader } from "./DetailPageHeader";
import { PageHeader } from "./PageTemplates";

const detailHeaderLayer = [":scope > .erp-detail-header"];

/** Presentation only: callers retain all permission, validation and request logic. */
export function ReviewWorkspace({ title, description, actions, status, back, metadata, children, decision, history, stickyDecision = false, decisionLayout = "sidebar", historyExpanded = false, className = "" }: {
  title: string;
  description: string;
  actions?: ReactNode;
  back?: { label: string; onClick: () => void; disabled?: boolean };
  status: ReactNode;
  metadata: { key: string; label: string; value: ReactNode }[];
  children: ReactNode;
  decision: ReactNode;
  history: ReactNode;
  stickyDecision?: boolean;
  decisionLayout?: "sidebar" | "inline" | "summary";
  historyExpanded?: boolean;
  className?: string;
}) {
  const page = useRef<HTMLElement>(null);
  useStickyStack(page, back && stickyDecision && decisionLayout === "sidebar" ? detailHeaderLayer : undefined);
  return <section ref={page} className={`erp-workspace review-workspace${className ? ` ${className}` : ""}`}>
    {back ? <DetailPageHeader title={title} description={description} actions={actions} back={back} status={status} /> : <PageHeader title={title} description={description} actions={actions} />}
    <div className="review-context">
      {!back && <div className="review-context-status"><span>待办状态</span>{status}</div>}
      <dl className="review-metadata">{metadata.map(item => <div key={item.key}><dt>{item.label}</dt><dd>{item.value}</dd></div>)}</dl>
    </div>
    <div className={`review-body review-body--${decisionLayout}`}>
      <div className="review-reading">
        <section aria-label="本次提交资料" className="review-material">
          <div className="review-section-heading"><h2>本次提交资料</h2><p>保留本次提交时的内容，作为本轮审核依据。</p></div>
          {children}
        </section>
        {decisionLayout === "inline" && <aside aria-label="审核处理" className="review-decision review-decision--inline">{decision}</aside>}
        {decisionLayout === "summary" && <aside aria-label="审核处理" className="review-outcome">{decision}</aside>}
        <section aria-label="处理记录" className="review-history"><details open={historyExpanded}><summary>处理记录</summary><div className="review-history-content">{history}</div></details></section>
      </div>
      {decisionLayout === "sidebar" && <aside aria-label="审核处理" className={`review-decision${stickyDecision ? " review-decision--compact" : ""}`}>
        {decision}
      </aside>}
    </div>
  </section>;
}
