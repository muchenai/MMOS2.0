import type { Key } from 'react';

export function mergePageSelection<T extends { key: string }>(previous: T[], page: T[], keys: Key[]) {
  const selected = new Set(keys);
  const current = new Map([...previous, ...page].map((row) => [row.key, row]));
  return [...current.values()].filter((row) => selected.has(row.key));
}
