import { Breadcrumb } from "antd";

export interface AppBreadcrumbItem {
  label: string;
  href?: string;
}

export function AppBreadcrumbs({ items, onNavigate }: {
  items: AppBreadcrumbItem[];
  onNavigate: (path: string) => void;
}) {
  return <Breadcrumb className="erp-breadcrumbs" aria-label="当前位置" items={items.map((item, index) => ({
    key: item.href ?? `current-${index}`,
    title: item.href ? <a href={item.href} onClick={(event) => {
      if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      onNavigate(item.href!);
    }}>{item.label}</a> : index === items.length - 1
      ? <strong aria-current="page">{item.label}</strong>
      : <span>{item.label}</span>,
  }))} />;
}
