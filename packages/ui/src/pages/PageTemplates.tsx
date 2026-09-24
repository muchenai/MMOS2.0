import type { ReactNode } from "react";
import { Button, Space, Tabs, Typography, type TabsProps } from "antd";

interface PageProps {
  title: string;
  description?: string;
  actions?: ReactNode;
  children: ReactNode;
}

export function PageHeader({
  title,
  description,
  actions,
}: Omit<PageProps, "children">) {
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
      {actions && <Space wrap className="mmos-page-actions">{actions}</Space>}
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
      {children}
      {onClear && <Button onClick={onClear}>清除条件</Button>}
    </section>
  );
}

export function EntityListPage({
  title,
  description,
  actions,
  filters,
  children,
}: PageProps & { filters?: ReactNode }) {
  return (
    <section className="erp-workspace">
      <PageHeader title={title} description={description} actions={actions} />
      <section className="mmos-work-card">
        {filters}
        <section className="erp-table-region" aria-label={`${title}表格区`}>
          {children}
        </section>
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
}: PageProps & { tabs?: TabsProps }) {
  return (
    <section className="erp-workspace">
      <PageHeader title={title} description={description} actions={actions} />
      <section className="mmos-detail-card">
        {tabs ? <Tabs className="mmos-tabs" {...tabs} /> : children}
      </section>
    </section>
  );
}
