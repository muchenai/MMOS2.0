/** The backend owns access. These flags distinguish hidden values from missing data. */
export type AmountPermissions = { value: boolean; cost: boolean; profit: boolean };
export type AmountKind = keyof AmountPermissions;
export function amountAllowed(source: unknown, kind: AmountKind) {
  return (source as { amount_permissions?: Partial<AmountPermissions> } | null | undefined)?.amount_permissions?.[kind] !== false;
}
export function quoteAllowed(source: unknown) {
  return (source as { can_view_quote?: boolean } | null | undefined)?.can_view_quote ?? amountAllowed(source, 'value');
}
export function marginAllowed(source: unknown) {
  return amountAllowed(source, 'profit') && amountAllowed(source, 'value');
}
export function metricPermitted(metric: unknown) {
  return (metric as { permitted?: boolean } | null | undefined)?.permitted !== false;
}
