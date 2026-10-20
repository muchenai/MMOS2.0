import type { ReactNode } from 'react';

export function IdentityRows({ rows }: { rows: { key: string; label: string; status: ReactNode; detail: ReactNode }[] }) {
  return <dl className="mmos-identity-rows">{rows.map(row => <div className="mmos-identity-row" key={row.key}><dt>{row.label}</dt><dd>{row.status}</dd><dd>{row.detail}</dd></div>)}</dl>;
}
