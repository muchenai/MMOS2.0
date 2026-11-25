import { useRef, type ReactNode } from "react";
import { Button, Space, Tabs, Typography, type TabsProps } from "antd";

import { DetailPageHeader } from "./DetailPageHeader";
import { useStickyStack } from "../layout/useStickyStack";

const listLayers = [
  ":scope > .erp-page-header",
  ":scope > .erp-filter-panel, :scope > .hr-approval-filters, :scope > .commercial-toolbar",
  ":scope > .erp-table-region > .erp-filter-panel",
];

interface PageProps {
  title: string;
  status?: ReactNode;
  description?: string;
  actions?: ReactNode;
  children: ReactNode;
  back?: { label: string; onClick: () => void; disabled?: boolean };
}

export function PageHeader({
  title,
  description,
  actions,
  back,
  status,
}: Omit<PageProps, "children">) {
  if (back) return <DetailPageHeader title={title} back={back} status={status} description={description} actions={actions} />;
  return (
    <header className="erp-page-header">
      <div>
        <Typography.Title id="page-title" level={1} tabIndex={-1}>
          {title}
        </Typography.Title>
        {description && (
          <Typography.Paragraph type="secondary">
            {description}
          </Typography.Paragraph>
        )}
      </div>
      {actions && <Space wrap>{actions}</Space>}
    </header>
  );
}

export function FilterPanel({
  children,
  onClear,
}: {
  children: ReactNode;
  onClear?: () => void;
}) {
  return (
    <section className="erp-filter-panel" aria-label="筛选条件">
      <Space wrap>
        {children}
        {onClear && <Button onClick={onClear}>清除条件</Button>}
      </Space>
    </section>
  );
}

export function EntityListPage({
  title,
  description,
  actions,
  filters,
  summary,
  variant,
  showHeader = true,
  stickyLayers = listLayers,
  children,
}: PageProps & { filters?: ReactNode; summary?: ReactNode; variant?: "commercial"; showHeader?: boolean; stickyLayers?: readonly string[] }) {
  const root = useRef<HTMLElement>(null);
  useStickyStack(root, stickyLayers);
  return (
    <section ref={root} id={showHeader ? undefined : "page-title"} tabIndex={showHeader ? undefined : -1} aria-label={showHeader ? undefined : title} className={`erp-workspace${variant === "commercial" ? " commercial-page commercial-entity-list" : ""}`}>
      {showHeader && <PageHeader title={title} description={description} actions={actions} />}
      {summary}
      {filters}
      <section className="erp-table-region" aria-label={`${title}表格区`}>
        {children}
      </section>
    </section>
  );
}

export function ObjectDetailPage({
  title,
  description,
  actions,
  children,
  tabs,
  back,
  status,
}: PageProps & { tabs?: TabsProps }) {
  return (
    <section className="erp-workspace">
      <DetailPageHeader title={title} description={description} actions={actions} back={back} status={status} />
      {tabs ? <Tabs {...tabs} /> : children}
    </section>
  );
}
