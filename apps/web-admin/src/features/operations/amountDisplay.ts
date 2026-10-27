/** Decimal API amounts stay exact in labels; chart coordinates alone use floating point. */
export function operatingAmount(value: string | null | undefined): string {
  if (value == null) return '—';
  const match = /^(-?)(\d+)(?:\.(\d*))?$/.exec(value);
  if (!match) return '—';
  const fraction = (match[3] ?? '').padEnd(3, '0');
  const cents = BigInt(match[2]) * 100n + BigInt(fraction.slice(0, 2)) + (Number(fraction[2]) >= 5 ? 1n : 0n);
  const whole = (cents / 100n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  return `${match[1] && cents !== 0n ? '-' : ''}${whole}.${(cents % 100n).toString().padStart(2, '0')}`;
}
