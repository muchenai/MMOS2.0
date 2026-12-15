import type { ReactNode } from "react";
import { Button, Space, Tooltip } from "antd";

export type DetailPageHeaderProps = {
  title: string;
  avatar?: ReactNode;
  back?: { label: string; onClick: () => void; disabled?: boolean };
  status?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  className?: string;
  headingLevel?: 1 | 2;
};

export function DetailPageHeader({ title, avatar, back, status, description, actions, className = "", headingLevel = 1 }: DetailPageHeaderProps) {
  const Heading = headingLevel === 1 ? "h1" : "h2";
  return <header className={`erp-detail-header${className ? ` ${className}` : ""}`}>
    <div className="erp-detail-header-main">
      {back && <Tooltip title={back.label}>
        <Button type="text" className="erp-detail-back" aria-label={back.label} onClick={back.onClick} disabled={back.disabled}
          icon={<svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="m15 4-8 8 8 8" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" /></svg>} />
      </Tooltip>}
      {avatar}
      <div className="erp-detail-header-identity">
        <div className="erp-detail-header-title"><Heading id={headingLevel === 1 ? "page-title" : undefined} tabIndex={-1}>{title}</Heading>{status}</div>
        {description && <div className="erp-detail-header-description">{description}</div>}
      </div>
    </div>
    {actions && <Space wrap className="erp-detail-header-actions">{actions}</Space>}
  </header>;
}
